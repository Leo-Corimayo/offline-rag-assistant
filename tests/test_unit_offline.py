# -*- coding: utf-8 -*-
"""Fast offline unit tests (zero external services or Ollama required)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASIS = os.path.join(ROOT, "asistente")
if ASIS not in sys.path:
    sys.path.insert(0, ASIS)

from comun import (
    consulta_limpia,
    entidades_respuesta,
    es_afirmacion,
    terminos_clave,
    tiene_portugues,
    trocear,
)
from ficha import aplicar_actualizacion, avanzar, campos_faltantes, ficha_vacia, puede_avanzar
from recuperacion import IndiceBM25, boost_literal, buscar_hibrido


class TestQueryAndGuardrails(unittest.TestCase):
    def test_consulta_limpia_strips_filler(self):
        q = "Por favor, estoy seguro de que ¿qué dice el libro sobre la Estrategia Barbell, verdad?"
        cleaned = consulta_limpia(q).lower()
        self.assertIn("barbell", cleaned)
        self.assertNotIn("por favor", cleaned)
        self.assertNotIn("estoy seguro", cleaned)

    def test_es_afirmacion_detects_claims(self):
        self.assertTrue(es_afirmacion("El Barbell es 50/50, ¿verdad?"))
        self.assertTrue(es_afirmacion("Creo que la Fase 2 es Visión"))
        self.assertFalse(es_afirmacion("¿Qué es la homeostasis?"))

    def test_tiene_portugues_detects_drift_without_false_positives(self):
        self.assertTrue(tiene_portugues("A melhoria contínua na organização não funciona."))
        self.assertFalse(tiene_portugues("La mejora continua del proceso de negocio beneficia al usuario."))

    def test_entidades_respuesta_extracts_percentages_and_proper_nouns(self):
        ents = entidades_respuesta("Según el texto, Hammer y Champy proponen mejoras del 90% en eficiencia.")
        self.assertIn("90%", ents)
        self.assertTrue(any("Hammer" in e for e in ents))

    def test_trocear_respects_overlap_and_min_length(self):
        self.assertEqual(trocear("texto muy corto"), [])
        text = " ".join(["Oración de prueba sobre reingeniería de procesos."] * 40)
        chunks = trocear(text, tam=300, solape=50)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(c) > 80 for c in chunks))


class TestHybridRetrieval(unittest.TestCase):
    def setUp(self):
        self.items = [
            {
                "imp": 128,
                "pdf": 138,
                "cap": "Cap. 3",
                "apartado": "Antifragilidad",
                "texto": "La Estrategia Barbell de Taleb combina 90% de seguridad extrema y 10% de especulación.",
                "vec": [1.0, 0.0, 0.0],
            },
            {
                "imp": 75,
                "pdf": 85,
                "cap": "Cap. 2",
                "apartado": "Manganelli y Klein",
                "texto": "Las fases de Manganelli y Klein son Preparación, Identificación, Visión, Solución y Transformación.",
                "vec": [0.0, 1.0, 0.0],
            },
            {
                "imp": 116,
                "pdf": 126,
                "cap": "Cap. 3",
                "apartado": "Minería de procesos",
                "texto": "La minería de procesos analiza registros de eventos para descubrir el flujo AS-IS real.",
                "vec": [0.0, 0.0, 1.0],
            },
        ]
        self.bm25 = IndiceBM25(self.items)

    def test_hybrid_search_retrieves_relevant_chunk(self):
        acc, _ = buscar_hibrido("Estrategia Barbell 90% seguridad", self.items, [0.98, 0.05, 0.0], self.bm25)
        self.assertTrue(acc)
        self.assertEqual(acc[0]["it"]["imp"], 128)

    def test_hybrid_search_rejects_out_of_scope_topic(self):
        acc, _ = buscar_hibrido("cláusulas de certificación ISO 9001", self.items, [0.1, 0.1, 0.1], self.bm25)
        self.assertEqual(acc, [])

    def test_boost_literal_recovers_rare_domain_term(self):
        terms = terminos_clave("barbell")
        boosted = boost_literal([], self.items, terms, idf={"barbell": 4.2})
        self.assertTrue(any(r["it"]["imp"] == 128 for r in boosted))

    def test_sample_markdown_corpus_parses_cleanly(self):
        from construir_indice import _extraer_texto_plano
        sample = os.path.join(ROOT, "sample_docs", "sample_bpr_guide.md")
        doc = _extraer_texto_plano(sample)
        self.assertGreaterEqual(doc["paginas_visor"], 6)
        self.assertTrue(all(len(p["texto"]) >= 80 for p in doc["paginas"]))


class TestStageStateMachine(unittest.TestCase):
    def test_cannot_advance_without_required_fields(self):
        f = ficha_vacia()
        self.assertFalse(puede_avanzar(f))
        self.assertEqual(campos_faltantes(f), ["nombre", "proposito"])
        ok, _ = avanzar(f)
        self.assertFalse(ok)
        self.assertEqual(f["etapa"], 1)

    def test_advances_once_stage_fields_are_filled(self):
        f = ficha_vacia()
        aplicar_actualizacion(f, {"nombre": "Inscripción", "proposito": "Gestionar exámenes"})
        self.assertTrue(puede_avanzar(f))
        ok, _ = avanzar(f)
        self.assertTrue(ok)
        self.assertEqual(f["etapa"], 2)


if __name__ == "__main__":
    unittest.main()
