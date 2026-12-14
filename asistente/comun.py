# -*- coding: utf-8 -*-
"""Utilidades compartidas (solo librería estándar en tiempo de ejecución)."""
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)


def cargar_config():
    with open(os.path.join(BASE, "config.json"), encoding="utf-8") as f:
        return json.load(f)


CFG = cargar_config()

STOP = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al",
    "y", "o", "u", "en", "con", "por", "para", "que", "se", "su", "sus", "es",
    "son", "como", "sobre", "entre", "este", "esta", "estos", "estas", "eso",
    "esa", "a", "ante", "bajo", "cabe", "contra", "desde", "hacia", "hasta",
    "según", "segun", "sin", "so", "tras", "the", "of", "and", "or", "in",
    "to", "for", "qué", "que", "cuál", "cual", "cómo", "como", "dónde",
    "donde", "quién", "quien", "libro", "dice", "dijeron", "explica",
    "concepto", "tema", "según", "segun", "hay", "tiene", "ser", "más",
    "mas", "muy", "ya", "no", "si", "sí", "lo", "le", "les", "me", "te",
    "nos", "qué", "cuál", "ciento", "porcentaje", "plantea", "menciona",
    "habla", "trata", "cuenta", "contame", "decime", "explicame", "acerca",
    "respecto", "cuando", "cuales", "cuáles", "quienes", "quiénes",
}


def norm(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s


def tokens(texto):
    n = norm(texto)
    palabras = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", n)
    out = []
    for p in palabras:
        if p in STOP:
            continue
        if len(p) < 3 and not any(c.isdigit() for c in p):
            continue
        out.append(p)
    return out


def capitulo(imp):
    if imp is None:
        return "Prólogo/Introducción"
    if imp <= 47:
        return "Cap. 1 Teoría General de Sistemas"
    if imp <= 111:
        return "Cap. 2 Reingeniería de las Organizaciones"
    if imp <= 131:
        return "Cap. 3 Reingeniería Sistémica en la Era Digital"
    return "Anexo IA generativa (Gramajo)"


def ollama_url():
    return CFG["ollama_url"].rstrip("/")


def post_json(path, payload, timeout=600):
    req = urllib.request.Request(
        ollama_url() + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req, timeout=timeout)


def get_json(path, timeout=10):
    req = urllib.request.Request(ollama_url() + path)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ollama_activo():
    try:
        get_json("/api/tags", timeout=3)
        return True
    except Exception:
        return False


def esperar_ollama(segundos=90):
    t0 = time.time()
    while time.time() - t0 < segundos:
        if ollama_activo():
            return True
        time.sleep(1)
    return False


def modelos_disponibles():
    try:
        d = get_json("/api/tags", timeout=8)
        nombres = []
        for m in d.get("models", []):
            n = m.get("name") or m.get("model") or ""
            nombres.append(n)
        return nombres
    except Exception:
        return []


def modelo_presente(nombre, lista=None):
    lista = lista if lista is not None else modelos_disponibles()
    n = nombre.lower()
    for x in lista:
        xl = x.lower()
        if xl == n or xl.startswith(n + ":") or n in xl:
            return True
    return False


def ram_total_gb():
    """RAM física total en GB (stdlib, Windows/Linux)."""
    try:
        if os.name == "nt":
            import ctypes
            class MEMSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            st = MEMSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return st.ullTotalPhys / (1024 ** 3)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024 ** 3)
    except Exception:
        return 0


def elegir_modelo_chat():
    """7b si hay RAM suficiente (>=12 GB); si no, el ligero. /config puede forzar."""
    forzado = CFG.get("modelo_chat_forzado")
    if forzado:
        return forzado
    if ram_total_gb() and ram_total_gb() < 12:
        return CFG.get("modelo_chat_ligero") or CFG["modelo_chat"]
    return CFG["modelo_chat"]


def embeber(textos):
    if not textos:
        return []
    with post_json("/api/embed", {"model": CFG["modelo_embeddings"], "input": textos}) as r:
        vecs = json.loads(r.read().decode("utf-8"))["embeddings"]
    out = []
    for v in vecs:
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / n for x in v])
    return out


def coseno(a, b):
    return sum(x * y for x, y in zip(a, b))


def etiqueta(it):
    if it.get("extra"):
        return "[Fuente adicional: %s]" % it.get("nombre", "archivo")
    if it.get("imp"):
        ubi = "pág. %s / visor %s" % (it["imp"], it["pdf"])
    else:
        ubi = "visor %s (sin número impreso)" % it["pdf"]
    ap = it.get("apartado") or ""
    if ap:
        return "[%s — %s, %s]" % (it.get("cap", ""), ap, ubi)
    return "[%s, %s]" % (it.get("cap", ""), ubi)


def citar_corta(it):
    if it.get("extra"):
        return "Fuente adicional: %s" % it.get("nombre", "archivo")
    if it.get("imp"):
        return "pág. %s / visor %s" % (it["imp"], it["pdf"])
    return "visor %s" % it.get("pdf", "?")


# --- Preparación de consultas (Bug B: la recuperación fallaba con relleno) ---

RE_RELLENO = re.compile(
    r"estoy\s+segur[oa]\s+(de\s+que|de\s+lo\s+que)?|creo\s+que|me\s+parece|"
    r"seg[uú]n\s+yo|supongo(?:\s+que)?|imagino(?:\s+que)?|no\s+es\s+as[ií]|"
    r"verdad\??|es\s+correcto\??|est[aá]\s+bien\??|por\s+favor|porfa|"
    r"quisiera\s+saber|me\s+podr[ií]as\s+decir|podr[ií]as\s+decirme|"
    r"dime|decime|contame|explicame|responderme|ayudame", re.I)

RE_ANDAMIO = re.compile(
    r"^\s*(¿+\s*)?(qu[eé]|cu[aá]l(?:es)?|c[oó]mo|d[oó]nde|qui[eé]n(?:es)?|"
    r"cu[aá]ndo|por\s*qu[eé]|para\s*qu[eé])\s+"
    r"(dice|propone|plantea|habla|menciona|define|explica|cuenta|trata|es|"
    r"son|significa|son\s+los|son\s+las)?\s*"
    r"(el\s+libro\s+(sobre|de|acerca\s+de)|sobre|de|acerca\s+de|en\s+el\s+libro)?\s*",
    re.I)

# Términos del dominio del libro: aunque no estén en el índice léxico, si
# aparecen literales en un fragmento, ese fragmento debe poder recuperarse.
TERMINOS_DOMINIO = {
    "barbell", "manganelli", "klein", "hammer", "champy", "tqm", "deming",
    "erp", "bpms", "bpm", "dto", "taleb", "antifragil", "bertalanffy",
    "parsons", "luhmann", "scrum", "kanban", "blockchain", "condor",
    "iso", "agil", "agile", "sprint", "gemelo", "mineria", "procesos",
    "reingenieria", "sistemas", "informacion",
}


def consulta_limpia(texto):
    """Quita muletillas y andamiaje de pregunta; conserva el contenido."""
    t = RE_RELLENO.sub(" ", texto or "")
    t = re.sub(r"[?¿!]+", " ", t)
    t = RE_ANDAMIO.sub("", t.strip(), count=1)
    t = re.sub(r"\s{2,}", " ", t).strip(" ,.;:")
    return t or (texto or "").strip()


def terminos_clave(texto):
    """Términos clave: tokens poco comunes + entidades + términos del dominio."""
    toks = tokens(texto)
    clave = [t for t in toks if len(t) >= 4]
    n = " " + norm(texto) + " "
    for d in TERMINOS_DOMINIO:
        if re.search(r"(?<![a-z0-9])" + re.escape(d) + r"(?![a-z0-9])", n):
            if d not in clave:
                clave.append(d)
    # entidades con mayúscula en el texto original (nombres propios)
    for m in re.finditer(r"\b[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{3,}\b", texto or ""):
        e = norm(m.group(0))
        if e not in STOP and e not in clave and len(e) >= 4:
            clave.append(e)
    return clave


def tiene_portugues(texto):
    """Detecta rasgos del portugués en una respuesta que debería ser español."""
    t = texto or ""
    if re.search(r"[ãõç]", t):
        return True
    # OJO: solo rasgos INEQUÍVOCAMENTE portugueses. Las formas sin tilde
    # ("negocio", "continua", "usuario", "tecnologia") también son español
    # válido y generaban falsos positivos; igual que "das", "pelo",
    # "entretanto" y "visando". "através" se escribe igual en ambos idiomas.
    return bool(re.search(
        r"\b(melhoria|estudante|gest[aã]o|"
        r"tamb[eé]m|ent[aã]o|est[aã]o|s[aã]o|op[cç][aã]o|"
        r"situa[cç][aã]o|organiza[cç][aã]o|informa[cç][aã]o|"
        r"neg\u00f3cio|cont\u00ednua|usu\u00e1rio|"
        r"asinar|pequena|aluno|n[aã]o|uma|ao|aos|"
        r"pela|muito|agora|depois)\b", t, re.I))


RE_AFIRMACION = re.compile(
    r"estoy\s+segur[oa]|creo\s+que|me\s+parece|es\s+correcto|verdad|"
    r"no\s+es\s+as[ií]|est[aá]\s+bien|insist|confirm[aá]", re.I)


def es_afirmacion(texto):
    """La persona afirma/verifica algo ('creo que X es Y, ¿verdad?')."""
    t = texto or ""
    if not t.strip():
        return False
    return bool(RE_AFIRMACION.search(t))


def entidades_respuesta(texto):
    """Entidades 'duras' a verificar contra los fragmentos: cifras,
    porcentajes y nombres propios (no palabras al inicio de oración)."""
    t = texto or ""
    ents = set()
    for m in re.finditer(r"\d+(?:[.,]\d+)?\s?%", t):
        ents.add(re.sub(r"\s", "", m.group(0)))
    for m in re.finditer(r"\b[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{3,}(?:\s+(?:de|del|la|las|los|y|&)\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{3,}|\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{3,}){0,2}", t):
        frag = m.group(0).strip()
        ini = t.rfind(".", 0, m.start()) + 1
        ini2 = t.rfind("\n", 0, m.start()) + 1
        ini = max(ini, ini2)
        if m.start() - ini < 3:  # probablemente inicio de oración
            continue
        ents.add(frag)
    return ents


def norm_simple(s):
    return " ".join(norm(s).split())


def comprobar_entorno(exigir_indice=True, exigir_chat=True):
    errores = []
    if not ollama_activo():
        errores.append("Ollama no responde en %s. Inicie el motor local con 'ollama serve'." % ollama_url())
        return errores
    mods = modelos_disponibles()
    elegido = elegir_modelo_chat()
    if not modelo_presente(CFG["modelo_embeddings"], mods):
        errores.append("Falta el modelo de embeddings '%s'. Ejecute: ollama pull %s" % (CFG["modelo_embeddings"], CFG["modelo_embeddings"]))
    if exigir_chat and not modelo_presente(elegido, mods):
        alternativas = [m for m in (CFG["modelo_chat"], CFG.get("modelo_chat_ligero")) if m and modelo_presente(m, mods)]
        if alternativas:
            elegido = alternativas[0]
        else:
            errores.append("Falta el modelo de chat '%s' (alternativa: '%s')." % (
                CFG["modelo_chat"], CFG.get("modelo_chat_ligero", "")))
    if exigir_chat and not errores:
        CFG["modelo_chat"] = elegido
    if exigir_indice:
        ruta = os.path.join(BASE, "indice.json")
        if not os.path.exists(ruta):
            errores.append("Falta asistente/indice.json. Genérelo con: python asistente/construir_indice.py --sample")
    return errores


def fatal(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(1)


def trocear(texto, tam=None, solape=None):
    tam = tam or CFG.get("tam_fragmento", 900)
    solape = solape or CFG.get("solape_fragmento", 140)
    texto = " ".join((texto or "").split())
    if len(texto) < 80:
        return []
    if len(texto) <= tam:
        return [texto]
    trozos, i = [], 0
    while i < len(texto):
        fin = min(i + tam, len(texto))
        if fin < len(texto):
            corte = max(texto.rfind(". ", i, fin), texto.rfind("; ", i, fin))
            if corte > i + tam // 2:
                fin = corte + 1
        t = texto[i:fin].strip()
        if len(t) > 80:
            trozos.append(t)
        if fin >= len(texto):
            break
        i = max(fin - solape, i + 1)
    return trozos
