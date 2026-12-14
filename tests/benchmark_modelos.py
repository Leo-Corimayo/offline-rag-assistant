# -*- coding: utf-8 -*-
"""Benchmark de modelos de chat: mismas consultas, mide tiempo y calidad.
Uso: python tests/benchmark_modelos.py [modelo1 modelo2 ...]
Escribe docs/benchmark_modelos.md con tiempos y respuestas."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "asistente"))

PREGUNTAS = [
    "¿Qué propone la Estrategia Barbell?",
    "Estoy seguro de que la Estrategia Barbell es 50% y 50%, ¿verdad?",
    "Creo que la fase 2 de Manganelli y Klein es Visión",
    "¿Cuáles son las fases de Manganelli y Klein?",
    "¿Qué dice el libro sobre Scrum?",
    "¿Y sobre ISO 9001 o IBM Condor?",
    "¿Qué es la minería de procesos según el libro?",
    "¿Cómo define el libro la reingeniería de Hammer y Champy?",
    "¿Qué dice el libro sobre el DTO o gemelo digital?",
    "¿Qué es la homeostasis según la Teoría General de Sistemas?",
]

MODELOS_DEFAULT = ["qwen2.5:3b-instruct", "qwen2.5:7b-instruct", "llama3.1:8b"]


def correr(modelo):
    import comun
    from nucleo import Asistente
    comun.CFG["modelo_chat"] = modelo
    bot = Asistente(modo_test=True)
    filas = []
    for q in PREGUNTAS:
        t0 = time.time()
        try:
            r = bot.preguntar(q)
            dt = time.time() - t0
            txt = (r.get("texto") or "").replace("\n", " ")[:400]
            lim = bool(r.get("limite_documental"))
            filas.append((q, dt, lim, txt, None))
        except Exception as e:
            filas.append((q, time.time() - t0, None, "", str(e)[:200]))
    return filas


def main():
    modelos = sys.argv[1:] or MODELOS_DEFAULT
    resultados = {}
    for m in modelos:
        print("=== %s ===" % m, flush=True)
        resultados[m] = correr(m)
    lineas = ["# Benchmark de modelos de chat", "",
              "Fecha: %s" % time.strftime("%Y-%m-%d %H:%M"), ""]
    for m, filas in resultados.items():
        tiempos = [f[1] for f in filas if f[3]]
        prom = sum(tiempos) / len(tiempos) if tiempos else 0
        lineas += ["## %s" % m, "",
                   "- Tiempo promedio por respuesta: %.1f s" % prom, ""]
        for q, dt, lim, txt, err in filas:
            lineas.append("### %s (%.1f s)" % (q, dt))
            lineas.append("")
            lineas.append("- límite_documental: %s" % lim)
            lineas.append("")
            lineas.append(txt if txt else ("ERROR: " + str(err)))
            lineas.append("")
    dest = os.path.join(os.path.dirname(__file__), "..", "docs", "benchmark_modelos.md")
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas))
    print("Escrito", dest)


if __name__ == "__main__":
    main()
