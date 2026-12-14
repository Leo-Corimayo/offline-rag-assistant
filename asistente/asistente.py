# -*- coding: utf-8 -*-
"""Interfaz de consola."""
import os
import sys

_base = os.path.dirname(os.path.abspath(__file__))
if _base not in sys.path:
    sys.path.insert(0, _base)

from nucleo import Asistente


def main():
    try:
        bot = Asistente()
    except Exception as e:
        print(e)
        sys.exit(1)
    print("Asistente de Reingeniería de Procesos (local, sin Internet). /ayuda para comandos.")
    print("La decisión y validación final de cualquier rediseño es suya.\n")
    primera = True
    while True:
        if primera:
            texto, primera = "__PRESENTACION__", False
            r = bot.presentacion()
        else:
            try:
                texto = input("\nUsted> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not texto:
                continue
            estado = {"tokens": 0}

            def _progreso(_tok):
                estado["tokens"] += 1
                print("\rConsultando modelo local... (%d tokens)" % estado["tokens"], end="", flush=True)

            r = bot.preguntar(texto, stream_cb=_progreso)
            if estado["tokens"]:
                print("\r" + " " * 48 + "\r", end="", flush=True)
        print()
        print(r.get("texto", ""))
        if r.get("tipo") == "salir":
            break
        if r.get("limite_documental"):
            print("\n(Recuperación: sin fragmentos suficientes del libro.)")


if __name__ == "__main__":
    main()
