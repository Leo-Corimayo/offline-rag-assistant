# -*- coding: utf-8 -*-
"""Extrae el PDF a libro_paginas.json (requiere pypdf; solo PC de preparación)."""
import json
import os
import re
import sys

_base = os.path.dirname(os.path.abspath(__file__))
if _base not in sys.path:
    sys.path.insert(0, _base)

from comun import BASE, CFG, ROOT, capitulo, norm

try:
    from pypdf import PdfReader
except ImportError:
    sys.exit("Falta pypdf. En la PC de preparación: pip install pypdf")


def ruta_pdf():
    if len(sys.argv) > 1:
        return sys.argv[1]
    libro = os.path.join(ROOT, "libro")
    preferido = os.path.join(libro, "ReingenieriaProcesos-Definitivo2026-EDITADO-Libro.pdf")
    if os.path.isfile(preferido):
        return preferido
    if os.path.isdir(libro):
        for n in os.listdir(libro):
            if n.lower().endswith(".pdf"):
                return os.path.join(libro, n)
    return preferido


def arreglar_texto(bruto):
    t = bruto or ""
    t = t.replace("\u00ad", "")  # soft hyphen
    t = t.replace("\xa0", " ")
    # unir palabras partidas al final de línea: reingenie-\nría
    t = re.sub(r"(\w)-\n(\w)", r"\1\2", t)
    t = re.sub(r"(\w)-\r\n(\w)", r"\1\2", t)
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    # quitar número de página impresa suelto al inicio o final
    t = re.sub(r"^\s*\d{1,3}\s*\n", "", t)
    t = re.sub(r"\n\s*\d{1,3}\s*$", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    lineas = []
    for ln in t.split("\n"):
        lineas.append(ln.strip())
    t = "\n".join(lineas)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t


def parsear_indice(paginas_texto, offset):
    """Lee el índice (páginas visor 7-10) y arma (pag_impresa, titulo)."""
    entradas = []
    patron = re.compile(
        r"(.+?)\s*(?:\.{2,}|\s{2,})\s*P[áa]g\.?\s*(\d{1,3})\s*$",
        re.I | re.M,
    )
    for visor in range(7, 11):
        if visor > len(paginas_texto):
            break
        txt = paginas_texto[visor - 1]
        for m in patron.finditer(txt):
            tit = re.sub(r"\s+", " ", m.group(1)).strip(" .-")
            if len(tit) < 8:
                continue
            imp = int(m.group(2))
            entradas.append((imp, tit))

    # Anexo de Gramajo (impresas 132-137 / visor 142-147)
    entradas.append((132, "Anexo: Aplicación de IA Generativa para Agentes Especializados (Gramajo)"))
    entradas.append((134, "Anexo: Ingeniería de Prompts como Transferencia de Conocimiento"))
    entradas.append((136, "Anexo: Prompt de Especialización Académica (AS-IS, TO-BE, KPIs, Gestión del Cambio)"))
    entradas.append((137, "Anexo: Estructura Obligatoria y Conclusiones de la Experiencia"))

    entradas.sort(key=lambda x: x[0])
    # deduplicar misma página: conservar el más específico (último)
    por_pag = {}
    for imp, tit in entradas:
        por_pag[imp] = tit
    return [(k, por_pag[k]) for k in sorted(por_pag)]


def apartado_de(imp, toc):
    if imp is None:
        return "Prólogo/Introducción"
    actual = "Inicio del capítulo"
    for p, tit in toc:
        if p <= imp:
            actual = tit
        else:
            break
    return actual


def extraer():
    pdf = ruta_pdf()
    if not os.path.isfile(pdf):
        sys.exit("No se encontró el PDF en libro/. Esperado: " + pdf)
    offset = CFG["offset_paginas"]
    reader = PdfReader(pdf)
    paginas = []
    textos_raw = []
    for n, pag in enumerate(reader.pages, start=1):
        bruto = pag.extract_text() or ""
        texto = arreglar_texto(bruto)
        textos_raw.append(texto)
        imp = n - offset if n > offset else None
        paginas.append({
            "visor": n,
            "impresa": imp,
            "cap": capitulo(imp),
            "apartado": "",
            "texto": texto,
            "chars": len(texto),
        })
    toc = parsear_indice(textos_raw, offset)
    for p in paginas:
        p["apartado"] = apartado_de(p["impresa"], toc)

    avisos = []
    if len(paginas) != 147:
        avisos.append("El visor tiene %s páginas (se esperaban 147)." % len(paginas))
    v11 = paginas[10]["texto"] if len(paginas) >= 11 else ""
    if "Capítulo 1" not in v11 and "Capitulo 1" not in v11 and "Cap" not in v11:
        avisos.append("La página visor 11 no parece la portadilla del Cap. 1.")
    if paginas[56]["impresa"] != 47:
        avisos.append("visor 57 no mapea a impresa 47 (offset mal?).")
    if paginas[57]["impresa"] != 48:
        avisos.append("visor 58 no mapea a impresa 48.")

    salida = os.path.join(BASE, "libro_paginas.json")
    doc = {
        "pdf": os.path.basename(pdf),
        "paginas_visor": len(paginas),
        "offset": offset,
        "toc": [{"impresa": a, "titulo": b} for a, b in toc],
        "avisos": avisos,
        "paginas": paginas,
    }
    with open(salida, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)

    print("Páginas extraídas:", len(paginas))
    print("Entradas de índice (TOC) registradas:", len(toc))
    print("Guardado:", salida)
    for a in avisos:
        print("AVISO:", a)

    # Muestra de control
    for visor in (1, 11, 12, 13, 57, 58, 84, 85, 138, 142, 147):
        if visor > len(paginas):
            continue
        p = paginas[visor - 1]
        print("--- visor %s / impresa %s / %s ---" % (p["visor"], p["impresa"], p["apartado"][:60]))
        print((p["texto"][:180] + "...").replace("\n", " "))
    return doc


if __name__ == "__main__":
    extraer()
