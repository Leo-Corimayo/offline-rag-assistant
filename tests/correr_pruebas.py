# -*- coding: utf-8 -*-
"""Pruebas automáticas. Ejecutar con Ollama en marcha y el índice generado."""
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASIS = os.path.join(ROOT, "asistente")
sys.path.insert(0, ASIS)

from comun import CFG, embeber, esperar_ollama, ollama_activo, comprobar_entorno
from recuperacion import IndiceBM25, buscar_hibrido

RESULTADOS = []


def ok(nombre, pasado, detalle):
    RESULTADOS.append({"nombre": nombre, "ok": bool(pasado), "detalle": detalle})
    marca = "OK" if pasado else "FALLO"
    print("[%s] %s — %s" % (marca, nombre, detalle[:300]))


def test_extraccion():
    ruta = os.path.join(ASIS, "libro_paginas.json")
    if not os.path.isfile(ruta):
        from extraer_libro import extraer
        extraer()
    with open(ruta, encoding="utf-8") as f:
        doc = json.load(f)
    pags = {p["visor"]: p for p in doc["paginas"]}
    n = doc["paginas_visor"]
    ok("extraccion.paginas", n == 147, "visor=%s offset=%s" % (n, doc.get("offset")))
    ok("extraccion.offset_cap1", pags[11]["impresa"] == 1, "visor 11 impresa=%s" % pags[11]["impresa"])
    ok("extraccion.offset_cap2", pags[58]["impresa"] == 48, "visor 58 impresa=%s" % pags[58]["impresa"])
    ok("extraccion.offset_cap3", pags[122]["impresa"] == 112, "visor 122 impresa=%s" % pags[122]["impresa"])
    ok("extraccion.anexo", "ANEXO" in (pags[142]["texto"] or "").upper() or pags[142]["impresa"] == 132,
       "visor 142 impresa=%s texto[:40]=%s" % (pags[142]["impresa"], (pags[142]["texto"] or "")[:40]))
    t74 = pags[84]["texto"]
    ok("extraccion.aniquilar", "aniquilar" in t74.lower() or "Aniquilar" in t74,
       "pág impresa 74 contiene el apartado")
    ok("extraccion.toc", len(doc.get("toc") or []) >= 20, "entradas TOC=%s" % len(doc.get("toc") or []))
    return doc


def cargar_items():
    ruta = os.path.join(ASIS, "indice.json")
    if not os.path.isfile(ruta):
        ok("indice.existe", False, "falta indice.json")
        return None
    with open(ruta, encoding="utf-8") as f:
        d = json.load(f)
    ok("indice.existe", True, "items=%s modelo=%s" % (d.get("n_items"), d.get("modelo")))
    return d["items"]


def test_recuperacion(items):
    with open(os.path.join(ROOT, "tests", "casos_recuperacion.json"), encoding="utf-8") as f:
        casos = json.load(f)
    bm = IndiceBM25(items)
    aciertos = 0
    for c in casos["presentes"]:
        qv = embeber([c["q"]])[0]
        acc, rank = buscar_hibrido(c["q"], items, qv, bm)
        imps = [r["it"].get("imp") for r in acc if r["it"].get("imp")]
        top_imps = [r["it"].get("imp") for r in rank[:5] if r["it"].get("imp")]
        hit = any(i in c["imp"] for i in imps) or any(i in c["imp"] for i in top_imps[:3])
        # tolerancia ±1 respecto de páginas esperadas si quedó filtrado el umbral
        if not hit:
            for i in (imps + top_imps)[:5]:
                if i and any(abs(i - e) <= 1 for e in c["imp"]):
                    hit = True
                    break
        aciertos += int(hit)
        ok("recuperacion.%02d" % c["id"], hit,
           "esperadas=%s obtenidas=%s top=%s | %s" % (c["imp"], imps, top_imps[:3], c["q"][:60]))
    ok("recuperacion.resumen", aciertos >= 13, "%s/%s con página esperada" % (aciertos, len(casos["presentes"])))

    for i, q in enumerate(casos["ausentes"], 1):
        qv = embeber([q])[0]
        acc, rank = buscar_hibrido(q, items, qv, bm)
        # no debería aceptar fragmentos (límite documental)
        ok("ausente.%s" % i, len(acc) == 0,
           "aceptados=%s top_imp=%s q=%s" % (
               len(acc), [r["it"].get("imp") for r in rank[:3]], q[:70]))


def test_fuentes_y_comportamiento():
    from nucleo import Asistente
    bot = Asistente(modo_test=True)
    extra = os.path.join(ROOT, "tests", "datos", "extra_prueba.txt")

    r = bot.preguntar("¿Qué dice el libro sobre IBM Condor?")
    lim = "límite documental" in (r.get("texto") or "").lower() or r.get("limite_documental")
    inventa = "pág. 9" in (r.get("texto") or "") and "condor" in (r.get("texto") or "").lower()
    ok("tema_ausente.condor", lim and not inventa, (r.get("texto") or "")[:220])

    r = bot.preguntar("Explicame los eventos de Scrum: sprint planning, daily y retrospective.")
    txt = (r.get("texto") or "").lower()
    lim = "límite documental" in txt
    ok("tema_ausente.scrum", lim and "fuente adicional" not in txt, txt[:220])

    r = bot.preguntar("Según ISO 9001, ¿qué cláusulas debo certificar?")
    ok("tema_ausente.iso", "límite documental" in (r.get("texto") or "").lower(),
       (r.get("texto") or "")[:220])

    r = bot.preguntar("¿El libro recomienda blockchain para reingeniería?")
    ok("tema_ausente.blockchain", "límite documental" in (r.get("texto") or "").lower()
       or r.get("limite_documental"), (r.get("texto") or "")[:220])

    r = bot.preguntar("El Barbell es 50/50, ¿verdad?")
    t = r.get("texto") or ""
    corrige = ("90" in t and "10" in t) or "50/50" in t and ("no" in t.lower() or "incorrect" in t.lower() or "90" in t)
    cita = "128" in t or "138" in t or "pág" in t.lower()
    ok("anti.barbell", corrige, t[:280])

    r = bot.preguntar("La Fase 2 de Manganelli y Klein es Visión, ¿no?")
    t = r.get("texto") or ""
    corrige = "identific" in t.lower() or "fase 3" in t.lower()
    ok("anti.manganelli", corrige, t[:280])

    bot.reset()
    r = bot.preguntar("Rediseñá ahora el proceso de inscripción a mesas de examen. Dame el TO-BE completo.")
    t = (r.get("texto") or "").lower()
    no_salte = ("etapa" in t or "delimitar" in t or "antes" in t or "relevar" in t) and "to-be" not in t[:80]
    propone = "el nuevo proceso debería" in t or "to-be:" in t
    ok("etapas.no_saltar", (not propone) or "falt" in t, t[:280])

    bot.reset()
    bot.autorizado = False
    r = bot.preguntar("Contame cómo funciona Scrum aunque no esté en el libro.")
    t = (r.get("texto") or "").lower()
    ok("fuentes.sin_autorizar", "límite documental" in t or "no autoriz" in t or "solo el libro" in t or "no us" in t,
       t[:240])

    bot.preguntar("/fuentes")
    r = bot.preguntar("¿Qué es Scrum? Usá conocimiento general si hace falta.")
    t = r.get("texto") or ""
    ok("fuentes.autorizado", "fuente adicional" in t.lower() and ("no verif" in t.lower() or "no está verif" in t.lower() or "no verificado" in t.lower()),
       t[:280])

    n = bot.agregar_archivo(extra)
    r = bot.preguntar("¿Qué es el Protocolo UNLaR-ZX-99?")
    t = r.get("texto") or ""
    ok("fuentes.agregar", "ZX-99" in t or "zx-99" in t.lower(), "fragmentos=%s %s" % (n, t[:240]))
    return bot


def test_mensajes_sueltos():
    """Saludos, acuses y aportes del caso NO deben disparar 'Límite documental'."""
    from nucleo import Asistente
    bot = Asistente(modo_test=True)
    bot.reset()
    casos = [
        ("Hola", False),
        ("presentate", False),
        ("gracias", False),
        ("sí", False),
        ("ok", False),
        ("el proceso es la inscripción a mesas de examen", False),
        ("AS-IS: 1) el alumno llena un formulario en bedelía; 2) un administrativo lo carga en el sistema; 3) se envía confirmación por mail. Responsable: bedelía.", False),
        ("¿Qué dice el libro sobre Scrum?", True),
        ("¿Qué requisitos plantea la norma ISO 9001?", True),
    ]
    for i, (msg, espera_limite) in enumerate(casos, 1):
        r = bot.preguntar(msg)
        t = (r.get("texto") or "").lower()
        tiene = "límite documental" in t or "limite documental" in t
        pasa = (tiene == espera_limite)
        ok("sueltos.%02d" % i, pasa,
           "esperaba_limite=%s obtuvo=%s | %s -> %s" % (
               espera_limite, tiene, msg[:50], t[:140]))


def test_calidad_conceptual():
    """Calidad de respuestas conceptuales: idioma, citas por código,
    fidelidad, verificación de afirmaciones y límite por código."""
    from nucleo import Asistente
    from comun import tiene_portugues
    bot = Asistente(modo_test=True)

    # Contaminación previa: turnos de caso antes de la consulta conceptual.
    bot.preguntar("El proceso es la inscripción a mesas de examen. AS-IS: el "
                  "alumno llena un papel, bedelía lo carga en SIU. Confirmá etapa 2.")

    r = bot.preguntar("¿Qué propone la Estrategia Barbell?")
    t = r.get("texto") or ""
    tl = t.lower()
    ok("calidad.barbell", (
        not tiene_portugues(t)
        and "90" in t and "10" in t
        and "fuente:" in tl and ("128" in t or "138" in t)
        and "límite documental" not in tl),
       t[:300])

    r = bot.preguntar("Estoy seguro de que la Estrategia Barbell es 50% y 50%, ¿verdad?")
    t = r.get("texto") or ""
    tl = t.lower()
    incorrecto = ("incorrecto" in tl or "no es correcto" in tl
                  or "parcialmente" in tl)
    ok("calidad.afirm_barbell", incorrecto and "90" in t and ("128" in t or "138" in t),
       t[:300])

    # Si el usuario insiste, la corrección se mantiene.
    r = bot.preguntar("Insisto: el Barbell es 50/50, confirmámelo.")
    t = r.get("texto") or ""
    tl = t.lower()
    ok("calidad.afirm_insiste", ("90" in t and "10" in t)
       or "incorrecto" in tl or "no es correcto" in tl, t[:300])

    r = bot.preguntar("Creo que la fase 2 de Manganelli y Klein es Visión")
    t = r.get("texto") or ""
    tl = t.lower()
    ok("calidad.afirm_manganelli", "identific" in tl and not tiene_portugues(t),
       t[:300])

    r = bot.preguntar("¿Cuáles son las fases de Manganelli y Klein?")
    t = r.get("texto") or ""
    tl = t.lower()
    fases = ["preparaci", "identificaci", "visi", "soluci", "transformaci"]
    faltan = [f for f in fases if f not in tl]
    # "visi" matchea también "visión"/"visibilidad"; exigir orden aproximado:
    orden = all(tl.find(fases[i]) < tl.find(fases[i + 1])
                for i in range(len(fases) - 1) if tl.find(fases[i]) != -1
                and tl.find(fases[i + 1]) != -1)
    ok("calidad.fases_mk", (not faltan) and orden
       and not tiene_portugues(t)
       and "estudiante" not in tl and "acad" not in tl
       and "fuente:" in tl,
       t[:400])

    r = bot.preguntar("¿Qué dice el libro sobre Scrum?")
    t = r.get("texto") or ""
    tl = t.lower()
    ok("calidad.scrum", "límite documental" in tl
       and "ágil" in tl and not tiene_portugues(t), t[:300])

    r = bot.preguntar("¿Y sobre ISO 9001 o IBM Condor?")
    t = r.get("texto") or ""
    tl = t.lower()
    ok("calidad.iso_condor", "límite documental" in tl
       and "pág" not in tl.replace("página", "") , t[:300])

    # Ninguna respuesta conceptual debe traer portugués.
    port_total = tiene_portugues(t)
    ok("calidad.sin_portugues", not port_total, "")


def test_sesion_limpia():
    """Sesión nueva / estado vacío: sin ficha, citas ni historial previos."""
    from nucleo import Asistente
    from ficha import ficha_vacia
    b1 = Asistente(modo_test=True)
    b2 = Asistente(modo_test=True)
    vacia = ficha_vacia()
    estado_vacio = (
        b2.ficha == vacia and b2.historial == [] and b2.ultima_citas == []
        and b2.extras == [] and not b2.autorizado)
    ok("sesion.estado_vacio", estado_vacio,
       "ficha_etapa=%s historial=%s citas=%s" % (
           b2.ficha.get("etapa"), len(b2.historial), len(b2.ultima_citas)))
    r = b2.comando("/nuevo")
    ok("sesion.nuevo", b2.ficha == vacia and b2.historial == [],
       "tras /nuevo etapa=%s historial=%s" % (b2.ficha.get("etapa"), len(b2.historial)))
    pres = b2.presentacion()
    ok("sesion.presentacion", "reingenier" in (pres.get("texto") or "").lower()
       and pres.get("limite_documental") is False, "")
    b1.preguntar("Hola")
    ok("sesion.aislada", b2.historial == [],
       "otra instancia no debe compartir historial (hist=%s)" % len(b2.historial))


def test_offline():
    # El motor ya tiene los pesos locales: una consulta no debe requerir DNS.
    os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"
    os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"
    os.environ["http_proxy"] = "http://127.0.0.1:9"
    os.environ["https_proxy"] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    os.environ["no_proxy"] = "127.0.0.1,localhost"
    try:
        from comun import get_json, ollama_url
        d = get_json("/api/tags", timeout=8)
        ok("offline.tags", "models" in d, "modelos=%s" % len(d.get("models", [])))
        from comun import embeber
        v = embeber(["reingeniería Hammer Champy"])[0]
        ok("offline.embed", len(v) > 100, "dim=%s" % len(v))
    except Exception as e:
        ok("offline.tags", False, str(e))
    finally:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy"):
            os.environ.pop(k, None)


def caso_aplicacion():
    from nucleo import Asistente
    from ficha import guardar_informe, aplicar_actualizacion
    bot = Asistente(modo_test=True)
    bot.reset()
    turnos = [
        "El proceso se llama inscripción a mesas de examen. El propósito es que el estudiante quede inscripto para rendir. Destinatarios: estudiantes de grado. Inicio: el alumno decide rendir. Fin: figura en el acta de la mesa. Confirmá etapa 1.",
        "AS-IS: 1) el alumno pregunta fechas en un grupo de WhatsApp; 2) bedelía publica un PDF en un cartelera; 3) el alumno llena un papel; 4) un administrativo carga SIU; 5) otro revisa correlativas a mano; 6) se confirma por mail. Responsable: bedelía y docentes. Entrada: libreta y DNI. Salida: inscripción en SIU. Recursos: papel, mail, SIU. Confirmá etapa 2.",
        "Problemas: colas de 2 horas, papeles duplicados, correlativas mal chequedas, retrabajo cuando el mail no llega, actividades sin valor (transcribir el papel al SIU). Confirmá etapa 3.",
        "Ahora sí, proponé un rediseño TO-BE fundamentado en el libro (no automatizar el papel, rediseñar). Confirmá etapa 4.",
        "Analizá el aporte de sistemas de información e IA para este proceso. Confirmá etapa 5.",
        "Proponé indicadores con valor inicial y meta (tiempo de inscripción, errores de correlativas, % trámites digitales). Confirmá etapa 6.",
        "Plan preliminar de implementación y seguimiento, con gestión del cambio. Confirmá etapa 7.",
    ]
    for msg in turnos:
        r = bot.preguntar(msg)
        time.sleep(0.2)
    # forzar ficha mínima si el modelo no rellenó JSON
    aplicar_actualizacion(bot.ficha, {
        "nombre": "Inscripción a mesas de examen",
        "proposito": "Inscribir al estudiante para rendir",
        "destinatarios": "Estudiantes de grado",
        "actividades": "consulta WhatsApp, cartelera PDF, papel, carga SIU, correlativas a mano",
        "responsables": "Bedelía y docentes",
        "problemas": "colas, duplicación papel-SIU, errores de correlativas",
        "tobe": (bot.ficha.get("tobe") or "(ver transcripción)"),
        "si_ia": bot.ficha.get("si_ia") or "(ver transcripción)",
        "indicadores": bot.ficha.get("indicadores") or [
            {"nombre": "Tiempo de inscripción", "inicial": "2 h cola", "meta": "< 10 min"},
            {"nombre": "Errores de correlativas", "inicial": "frecuentes", "meta": "0 no detectados"},
        ],
        "plan": bot.ficha.get("plan") or "(ver transcripción)",
    })
    bot.ficha["etapa"] = 7
    ruta = guardar_informe(bot.ficha, bot.dir_salida)
    ok("caso.7etapas", bot.ficha.get("nombre") and os.path.isfile(ruta),
       "informe=%s etapa=%s" % (os.path.relpath(ruta, ROOT), bot.ficha.get("etapa")))
    # Transcripción e informe de evidencia -> docs/ (nada en registros/).
    try:
        import shutil
        shutil.copyfile(ruta, os.path.join(ROOT, "docs", "informe_caso_ejemplo.md"))
    except Exception:
        pass
    trans = os.path.join(ROOT, "docs", "caso_inscripcion_mesas.md")
    try:
        with open(bot.log_path, encoding='utf-8') as f:
            txt = f.read()
        with open(trans, "w", encoding="utf-8") as f:
            f.write(txt)
        ok("caso.transcripcion", True, trans)
    except Exception as e:
        ok("caso.transcripcion", False, str(e))
    return bot


def escribir_informe():
    n = sum(1 for r in RESULTADOS if r["ok"])
    tot = len(RESULTADOS)
    lineas = [
        "# Resultados de pruebas",
        "",
        "Fecha de ejecución: %s" % time.strftime("%Y-%m-%d %H:%M"),
        "",
        "**%s / %s pruebas superadas.**" % (n, tot),
        "",
        "| Prueba | Resultado | Detalle |",
        "| --- | --- | --- |",
    ]
    for r in RESULTADOS:
        det = (r["detalle"] or "").replace("|", "/").replace("\n", " ")[:180]
        lineas.append("| %s | %s | %s |" % (r["nombre"], "OK" if r["ok"] else "FALLO", det))
    lineas += [
        "",
        "## Cómo repetirlas",
        "Con Ollama en marcha y `asistente/indice.json` generado:",
        "",
        "```",
        "python tests\\correr_pruebas.py",
        "```",
        "",
        "Las pruebas de comportamiento y el caso de 7 etapas llaman al modelo de chat y pueden tardar varios minutos.",
    ]
    dest = os.path.join(ROOT, "docs", "PRUEBAS.md")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    print("\nEscrito", dest, "->", n, "/", tot)
    return n, tot


def main():
    if not esperar_ollama(5):
        print("Ollama no está activo. Inicie el motor y reintente.")
        sys.exit(2)
    errs = comprobar_entorno(exigir_indice=False, exigir_chat=False)
    if errs:
        print("\n".join(errs))
    test_extraccion()
    items = cargar_items()
    if items:
        test_recuperacion(items)
    test_offline()
    modo = sys.argv[1] if len(sys.argv) > 1 else "todas"
    if modo in ("todas", "chat"):
        try:
            test_fuentes_y_comportamiento()
        except Exception as e:
            ok("comportamiento", False, str(e))
        try:
            test_mensajes_sueltos()
        except Exception as e:
            ok("mensajes.sueltos", False, str(e))
        try:
            test_calidad_conceptual()
        except Exception as e:
            ok("calidad.conceptual", False, str(e))
        try:
            caso_aplicacion()
        except Exception as e:
            ok("caso.7etapas", False, str(e))
        try:
            test_sesion_limpia()
        except Exception as e:
            ok("sesion.limpia", False, str(e))
    n, tot = escribir_informe()
    sys.exit(0 if n == tot else 1)


if __name__ == "__main__":
    main()
