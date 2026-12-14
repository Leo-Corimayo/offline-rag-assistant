# -*- coding: utf-8 -*-
"""Genera asistente/indice.json (embeddings + metadatos) con Ollama.

Uso:
  python asistente/construir_indice.py --sample
  python asistente/construir_indice.py ruta/al/documento.md
  python asistente/construir_indice.py ruta/al/libro.pdf
"""
import json
import os
import re
import sys

_base = os.path.dirname(os.path.abspath(__file__))
if _base not in sys.path:
    sys.path.insert(0, _base)

from comun import BASE, CFG, ROOT, comprobar_entorno, embeber, fatal, esperar_ollama, trocear


def _extraer_texto_plano(ruta):
    """Parsea un archivo .md/.txt por encabezados ## en páginas sintéticas."""
    with open(ruta, encoding="utf-8") as f:
        contenido = f.read()
    bloques = re.split(r"(?m)^##\s+", contenido)
    paginas = []
    visor = 1
    for i, bloque in enumerate(bloques):
        bloque = bloque.strip()
        if not bloque:
            continue
        lineas = bloque.splitlines()
        if i == 0:
            titulo = lineas[0].lstrip("# ").strip() or "Introducción"
            cuerpo = "\n".join(lineas[1:]).strip() if len(lineas) > 1 else bloque
        else:
            titulo = lineas[0].strip()
            cuerpo = "\n".join(lineas[1:]).strip()
        if len(cuerpo) < 80:
            continue
        paginas.append({
            "visor": visor,
            "impresa": visor,
            "cap": os.path.splitext(os.path.basename(ruta))[0],
            "apartado": titulo,
            "texto": cuerpo,
        })
        visor += 1
    return {"paginas_visor": len(paginas), "paginas": paginas}


def _resolver_fuente():
    sample = os.path.join(ROOT, "sample_docs", "sample_bpr_guide.md")
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg == "--sample":
            return sample
        return arg
    libro_dir = os.path.join(ROOT, "libro")
    if os.path.isdir(libro_dir):
        for nombre in sorted(os.listdir(libro_dir)):
            if nombre.lower().endswith(".pdf"):
                return os.path.join(libro_dir, nombre)
    if os.path.isfile(sample):
        return sample
    return None


def construir():
    if not esperar_ollama(20):
        fatal("Ollama no está activo. Inicie el motor (ollama serve) y reintente.")
    errs = comprobar_entorno(exigir_indice=False, exigir_chat=False)
    if errs:
        fatal("\n".join(errs))

    fuente = _resolver_fuente()
    if not fuente or not os.path.isfile(fuente):
        fatal("No se encontró documento fuente. Use --sample o pase la ruta a un .pdf/.md/.txt.")

    if fuente.lower().endswith(".pdf"):
        from extraer_libro import extraer
        sys.argv = [sys.argv[0], fuente]
        doc = extraer()
    else:
        doc = _extraer_texto_plano(fuente)

    items = []
    for p in doc["paginas"]:
        for t in trocear(p["texto"]):
            items.append({
                "pdf": p["visor"],
                "imp": p["impresa"],
                "cap": p["cap"],
                "apartado": p["apartado"],
                "texto": t,
            })
    print("%s secciones/páginas -> %s fragmentos. Embeddings con %s..." % (
        doc["paginas_visor"], len(items), CFG["modelo_embeddings"]))
    lote = 8
    for i in range(0, len(items), lote):
        vecs = embeber([x["texto"] for x in items[i:i + lote]])
        for x, v in zip(items[i:i + lote], vecs):
            x["vec"] = v
        print("  %s/%s" % (min(i + lote, len(items)), len(items)), flush=True)
    salida = os.path.join(BASE, "indice.json")
    with open(salida, "w", encoding="utf-8") as f:
        json.dump({
            "modelo": CFG["modelo_embeddings"],
            "offset": CFG["offset_paginas"] if fuente.lower().endswith(".pdf") else 0,
            "fuente": os.path.basename(fuente),
            "n_items": len(items),
            "items": items,
        }, f, ensure_ascii=False)
    mb = os.path.getsize(salida) / (1024 * 1024)
    print("Listo: %s (%.1f MB)" % (salida, mb))


if __name__ == "__main__":
    construir()
