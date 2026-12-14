# -*- coding: utf-8 -*-
"""Ficha del proceso y control de las 7 etapas."""
import json
import os
import re
from datetime import datetime

ETAPAS = [
    (1, "Delimitar el proceso, propósito y destinatarios"),
    (2, "Relevar el funcionamiento actual (AS-IS)"),
    (3, "Identificar problemas, demoras, duplicaciones y actividades sin valor agregado"),
    (4, "Formular y fundamentar el rediseño (TO-BE)"),
    (5, "Analizar el aporte de sistemas de información e IA"),
    (6, "Proponer indicadores (situación inicial vs esperada)"),
    (7, "Plan preliminar de implementación y seguimiento"),
]

CAMPOS = {
    1: ["nombre", "proposito", "destinatarios", "inicio", "fin"],
    2: ["actividades", "responsables", "entradas", "salidas", "recursos", "sistemas"],
    3: ["problemas"],
    4: ["tobe"],
    5: ["si_ia"],
    6: ["indicadores"],
    7: ["plan", "supuestos"],
}


def ficha_vacia():
    return {
        "etapa": 1,
        "confirmadas": [],
        "nombre": "",
        "proposito": "",
        "destinatarios": "",
        "inicio": "",
        "fin": "",
        "actividades": "",
        "responsables": "",
        "entradas": "",
        "salidas": "",
        "recursos": "",
        "sistemas": "",
        "problemas": "",
        "tobe": "",
        "si_ia": "",
        "indicadores": [],
        "plan": "",
        "supuestos": "",
        "notas": {str(i): "" for i in range(1, 8)},
        "historial_resumen": [],
    }


def etapa_completa(ficha, n):
    if n == 1:
        return bool(ficha.get("nombre") and ficha.get("proposito"))
    if n == 2:
        return bool(ficha.get("actividades") and ficha.get("responsables"))
    if n == 3:
        return bool(ficha.get("problemas"))
    if n == 4:
        return bool(ficha.get("tobe"))
    if n == 5:
        return bool(ficha.get("si_ia"))
    if n == 6:
        return bool(ficha.get("indicadores"))
    if n == 7:
        return bool(ficha.get("plan"))
    return False


def puede_avanzar(ficha):
    return etapa_completa(ficha, ficha.get("etapa", 1))


def campos_faltantes(ficha):
    """Campos mínimos que faltan para completar la etapa actual."""
    n = ficha.get("etapa", 1)
    faltan = []
    if n == 1:
        for c in ("nombre", "proposito"):
            if not ficha.get(c):
                faltan.append(c)
    elif n == 2:
        for c in ("actividades", "responsables"):
            if not ficha.get(c):
                faltan.append(c)
    elif n in (3, 4, 5, 7):
        clave = {3: "problemas", 4: "tobe", 5: "si_ia", 7: "plan"}[n]
        if not ficha.get(clave):
            faltan.append(clave)
    elif n == 6:
        if not ficha.get("indicadores"):
            faltan.append("indicadores")
    return faltan


def avanzar(ficha):
    if ficha["etapa"] < 7 and puede_avanzar(ficha):
        if ficha["etapa"] not in ficha["confirmadas"]:
            ficha["confirmadas"].append(ficha["etapa"])
        ficha["etapa"] += 1
        return True, "Pasamos a la etapa %s: %s" % (ficha["etapa"], dict(ETAPAS)[ficha["etapa"]])
    if ficha["etapa"] >= 7:
        return False, "Ya estamos en la última etapa. Puede pedir el informe con /informe."
    return False, "Todavía faltan datos de la etapa %s. Completemos esa ficha antes de rediseñar o avanzar." % ficha["etapa"]


def _truthy(v):
    if v is True:
        return True
    return str(v).strip().lower() in ("true", "1", "si", "sí", "yes")


MAPEO_CAMPO = {
    "nombre": "nombre", "proceso": "nombre", "proposito": "proposito",
    "propósito": "proposito", "destinatarios": "destinatarios",
    "inicio": "inicio", "fin": "fin",
    "actividades": "actividades", "actividad": "actividades",
    "actividades_as_is": "actividades", "as_is": "actividades",
    "responsables": "responsables", "responsable": "responsables",
    "entradas": "entradas", "salidas": "salidas",
    "recursos": "recursos", "sistemas": "sistemas",
    "problemas": "problemas", "problemas_detectados": "problemas",
    "tobe": "tobe", "redisenio": "tobe", "rediseño": "tobe",
    "tobe_propuesto": "tobe", "si_ia": "si_ia", "si": "si_ia",
    "ia": "si_ia", "plan": "plan", "supuestos": "supuestos",
}


def aplicar_actualizacion(ficha, data):
    if not isinstance(data, dict):
        return
    mapeo = MAPEO_CAMPO
    for k, v in data.items():
        if k in ("etapa", "etapa_sugerida", "confirmar_avance"):
            continue
        if k == "indicadores":
            if isinstance(v, str) and v.strip() and v.strip() != "(sin dato)":
                v = [{"nombre": v.strip()}]
            if isinstance(v, list):
                limpios = []
                for ind in v:
                    if isinstance(ind, dict):
                        limpios.append({
                            "nombre": str(ind.get("nombre", "")).strip(),
                            "inicial": str(ind.get("inicial", "")).strip(),
                            "meta": str(ind.get("meta", "")).strip(),
                        })
                    elif isinstance(ind, str) and ind.strip():
                        limpios.append({"nombre": ind.strip(), "inicial": "", "meta": ""})
                if limpios:
                    ficha["indicadores"] = limpios
            continue
        dest = mapeo.get(k)
        if dest and isinstance(v, str) and v.strip() and v.strip() != "(sin dato)":
            if v.strip().lower() in ("no", "n/a", "na", "-", "ninguno", "ninguna", "no aplica"):
                continue
            ficha[dest] = v.strip()
    if _truthy(data.get("confirmar_avance")) and puede_avanzar(ficha):
        if ficha["etapa"] not in ficha["confirmadas"]:
            ficha["confirmadas"].append(ficha["etapa"])
        ficha["etapa"] += 1


def _parsear_json_limpio(bloque):
    if not bloque:
        return None
    s = bloque.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
    s = re.sub(r"\s*```$", "", s)
    s = re.sub(r",\s*([\}\]])", r"\1", s)
    try:
        return json.loads(s)
    except Exception:
        i1 = s.find("{")
        i2 = s.rfind("}")
        if i1 != -1 and i2 != -1 and i2 > i1:
            sub = s[i1:i2 + 1]
            sub = re.sub(r",\s*([\}\]])", r"\1", sub)
            try:
                return json.loads(sub)
            except Exception:
                pass
    return None


CLAVES_FICHA = {
    "nombre", "proceso", "proposito", "propósito", "destinatarios",
    "inicio", "fin", "actividades", "actividad", "actividades_as_is",
    "as_is", "responsables", "responsable", "entradas", "salidas",
    "recursos", "sistemas", "problemas", "problemas_detectados", "tobe",
    "redisenio", "rediseño", "tobe_propuesto", "si_ia", "si", "ia",
    "plan", "supuestos", "indicadores", "etapa", "etapa_sugerida",
    "confirmar_avance",
}


_ETIQUETAS = {
    "nombre": r"(?:proceso\s+se\s+llama\s+|nombre(?:\s+del\s+proceso)?\s*[:\-]\s*)([^\n.;]+)",
    "proposito": r"prop[oó]sito(?:\s+del\s+proceso)?\s*(?:es\s+que|[:\-])\s*([^\n]+)",
    "destinatarios": r"destinatarios?\s*[:\-]\s*([^\n]+)",
    "inicio": r"(?<![a-z])inicio\s*[:\-]\s*([^\n]+)",
    "fin": r"(?<![a-z])fin\s*[:\-]\s*([^\n]+)",
    "responsables": r"responsables?\s*[:\-]\s*([^\n]+)",
    "entradas": r"entradas?\s*[:\-]\s*([^\n]+)",
    "salidas": r"salidas?\s*[:\-]\s*([^\n]+)",
    "recursos": r"recursos?\s*[:\-]\s*([^\n]+)",
    "sistemas": r"sistemas?\s*[:\-]\s*([^\n]+)",
    "problemas": r"problemas?\s*[:\-]\s*([^\n]+)",
    "tobe": r"(?:to-?be|redise[nñ]o)\s*[:\-]\s*([^\n]+)",
    "si_ia": r"(?:si[_\s/]*ia|sistemas?\s+de\s+informaci[oó]n(?:\s+e?\s*ia)?)\s*[:\-]\s*([^\n]+)",
    "plan": r"plan(?:\s+preliminar)?(?:\s+de\s+implementaci[oó]n)?\s*[:\-]\s*([^\n]+)",
    "supuestos": r"supuestos?\s*[:\-]\s*([^\n]+)",
}


def extraer_heuristico(texto):
    """Extracción determinística de campos con etiqueta o lista numerada.

    Alta precisión para respuestas estructuradas; devuelve claves crudas.
    """
    t = texto or ""
    out = {}
    for clave, patron in _ETIQUETAS.items():
        if clave in out:
            continue
        m = re.search(patron, t, re.I)
        if m:
            v = re.sub(r"\s+", " ", m.group(1)).strip(" .;,")
            # cortar en el siguiente "Confirmá"/cambio de etiqueta
            v = re.split(r"\s+(?:confirm\w*|pasemos|ahora\b|siguiente)", v, flags=re.I)[0].strip()
            # cortar en fin de oración seguida de mayúscula (siguiente etiqueta)
            v = re.split(r"\.\s+(?=[A-ZÁÉÍÓÚÑ])", v)[0].strip(" .;,")
            if len(v) > 2:
                out[clave] = v
    # Lista numerada de actividades: "1) ...; 2) ...; 3) ..."
    items = re.findall(
        r"\d+\s*[\)\.]\s*([^;\n]+?)(?=\s*;|\s*\.\s|\s*$)", t)
    items = [re.sub(r"\s+", " ", i).strip(" .") for i in items]
    items = [i for i in items if len(i) > 8]
    if len(items) >= 2 and "actividades" not in out:
        out["actividades"] = "; ".join(items)
    return out


def parsear_lineas_ficha(texto):
    """Parsea salida 'clave: valor' del extractor dedicado (modelos chicos)."""
    if not texto:
        return None
    data = {}
    for ln in texto.splitlines():
        m = re.match(r"^\s*([A-Za-z_áéíóúñÁÉÍÓÚÑ]{2,30})\s*:\s*(.*)$", ln)
        if not m:
            continue
        clave = m.group(1).strip().lower()
        if clave not in CLAVES_FICHA:
            continue
        valor = m.group(2).strip().strip('"')
        if not valor or valor.lower() in ("(nada)", "nada", "-"):
            continue
        data[clave] = valor
    return data or None


def _buscar_json_suelto(texto):
    """Último recurso: cualquier objeto JSON que parseé y tenga claves de ficha."""
    dec = json.JSONDecoder()
    mejor = None
    for m in re.finditer(r"\{", texto):
        try:
            obj, end = dec.raw_decode(texto, m.start())
        except Exception:
            continue
        if isinstance(obj, dict) and CLAVES_FICHA & set(obj.keys()):
            mejor = (m.start(), end, obj)  # quedarse con el último
    return mejor


def extraer_bloque_ficha(texto):
    if not texto:
        return "", None
    m = re.search(r"---+\s*FICHA\s*---+(.*?)---+FIN---+", texto, re.S | re.I)
    if m:
        visible = (texto[:m.start()] + texto[m.end():]).strip()
        data = _parsear_json_limpio(m.group(1))
        if not data:
            hallado = _buscar_json_suelto(m.group(1))
            if hallado:
                data = hallado[2]
        return visible, data
    # Bloque FICHA sin cerrar (modelos chicos a veces omiten ---FIN---).
    m_ab = re.search(r"---+\s*FICHA\s*---+(.*)", texto, re.S | re.I)
    if m_ab:
        cola = m_ab.group(1)
        data = _parsear_json_limpio(cola)
        if not data:
            hallado = _buscar_json_suelto(cola)
            if hallado:
                data = hallado[2]
        visible = texto[:m_ab.start()].strip()
        return visible, data
    m_code = re.search(r"```(?:json)?\s*(\{[\s\S]*?(?:nombre|proposito|actividades)[\s\S]*?\})\s*```", texto, re.I)
    if m_code:
        data = _parsear_json_limpio(m_code.group(1))
        if data and isinstance(data, dict):
            visible = (texto[:m_code.start()] + texto[m_code.end():]).strip()
            return visible, data
    hallado = _buscar_json_suelto(texto)
    if hallado:
        ini, fin, data = hallado
        visible = (texto[:ini] + texto[fin:]).strip()
        visible = re.sub(r"[ \t]+\n", "\n", visible)
        visible = re.sub(r"\n{3,}", "\n\n", visible).strip()
        return visible, data
    return texto, None


def registrar_nota(ficha, texto_usuario):
    k = str(ficha.get("etapa", 1))
    prev = ficha["notas"].get(k, "")
    ficha["notas"][k] = (prev + "\n" + texto_usuario).strip()


def texto_ficha(ficha):
    n = ficha.get("etapa", 1)
    nombre_et = dict(ETAPAS).get(n, "")
    lineas = [
        "ETAPA ACTUAL: %s de 7 — %s" % (n, nombre_et),
        "No saltees etapas. No propongas rediseño (etapa 4) si las etapas 1-3 no están cubiertas.",
        "Datos relevados hasta ahora:",
        "- Proceso: %s" % (ficha.get("nombre") or "(falta)"),
        "- Propósito: %s" % (ficha.get("proposito") or "(falta)"),
        "- Destinatarios: %s" % (ficha.get("destinatarios") or "(falta)"),
        "- Inicio/fin: %s / %s" % (ficha.get("inicio") or "(falta)", ficha.get("fin") or "(falta)"),
        "- Actividades AS-IS: %s" % (ficha.get("actividades") or "(falta)"),
        "- Responsables: %s" % (ficha.get("responsables") or "(falta)"),
        "- Entradas/salidas: %s / %s" % (ficha.get("entradas") or "(falta)", ficha.get("salidas") or "(falta)"),
        "- Recursos/sistemas: %s / %s" % (ficha.get("recursos") or "(falta)", ficha.get("sistemas") or "(falta)"),
        "- Problemas: %s" % (ficha.get("problemas") or "(falta)"),
        "- TO-BE: %s" % (ficha.get("tobe") or "(aún no)"),
        "- SI/IA: %s" % (ficha.get("si_ia") or "(aún no)"),
        "- Indicadores: %s" % (ficha.get("indicadores") or "(aún no)"),
        "- Plan: %s" % (ficha.get("plan") or "(aún no)"),
    ]
    if n <= 3:
        lineas.append("PROHIBIDO: describir un proceso TO-BE, 'el nuevo flujo debería...', o un plan de implementación.")
    return "\n".join(lineas)


def informe_markdown(ficha, transcripcion=""):
    inds = ficha.get("indicadores") or []
    filas = []
    for ind in inds:
        if isinstance(ind, dict):
            nombre, ini, meta = (ind.get("nombre", ""),
                                 ind.get("inicial", ""), ind.get("meta", ""))
            # Rescatar "valor inicial de X, meta de Y" embebido en el nombre.
            m = re.search(
                r"valor\s+inicial\s+(?:de|:)?\s*(.*?)(?:,|;|\.|$)\s*"
                r"(?:meta\s+(?:de|:)?\s*(.*?))?(?:\.|$)", nombre, re.I)
            if m and (not ini or not meta):
                if not ini and m.group(1):
                    ini = m.group(1).strip(" ,.;")
                if not meta and m.group(2):
                    meta = m.group(2).strip(" ,.;")
                nombre = re.sub(
                    r"[,.]?\s*valor\s+inicial.*$", "", nombre,
                    flags=re.I).strip(" ,.;") or nombre
            filas.append("| %s | %s | %s |" % (nombre, ini, meta))
        else:
            filas.append("| %s |  |  |" % ind)
    tabla = "\n".join(filas) if filas else "| (sin indicadores) |  |  |"
    return """# Informe de caso — Reingeniería de procesos

Generado: %s

## 1. Delimitación
- **Proceso:** %s
- **Propósito:** %s
- **Destinatarios:** %s
- **Inicio:** %s
- **Fin:** %s

## 2. AS-IS
- **Actividades:** %s
- **Responsables:** %s
- **Entradas:** %s
- **Salidas:** %s
- **Recursos:** %s
- **Sistemas:** %s

## 3. Problemas detectados
%s

## 4. TO-BE propuesto
%s

## 5. Aporte de sistemas de información e IA
%s

## 6. Indicadores
| Indicador | Valor inicial | Meta |
| --- | --- | --- |
%s

## 7. Plan de implementación y seguimiento
%s

## Supuestos a validar (decisión humana)
%s

---
La decisión y la validación final son de la persona usuaria. Este informe no sustituye la lectura del libro ni el juicio profesional.

## Notas por etapa
%s
""" % (
        datetime.now().strftime("%Y-%m-%d %H:%M"),
        ficha.get("nombre") or "(sin dato)",
        ficha.get("proposito") or "(sin dato)",
        ficha.get("destinatarios") or "(sin dato)",
        ficha.get("inicio") or "(sin dato)",
        ficha.get("fin") or "(sin dato)",
        ficha.get("actividades") or "(sin dato)",
        ficha.get("responsables") or "(sin dato)",
        ficha.get("entradas") or "(sin dato)",
        ficha.get("salidas") or "(sin dato)",
        ficha.get("recursos") or "(sin dato)",
        ficha.get("sistemas") or "(sin dato)",
        ficha.get("problemas") or "(sin dato)",
        ficha.get("tobe") or "(sin dato)",
        ficha.get("si_ia") or "(sin dato)",
        tabla,
        ficha.get("plan") or "(sin dato)",
        ficha.get("supuestos") or "(sin dato)",
        "\n".join("### Etapa %s\n%s\n" % (k, v) for k, v in sorted(ficha.get("notas", {}).items())),
    )


def guardar_informe(ficha, root, transcripcion=""):
    os.makedirs(os.path.join(root, "registros"), exist_ok=True)
    nombre = "informe_" + datetime.now().strftime("%Y%m%d_%H%M") + ".md"
    ruta = os.path.join(root, "registros", nombre)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(informe_markdown(ficha, transcripcion))
        if transcripcion:
            f.write("\n\n## Transcripción\n\n")
            f.write(transcripcion)
    return ruta
