# -*- coding: utf-8 -*-
"""Búsqueda híbrida: coseno (embeddings) + BM25. Solo librería estándar."""
import math
import re
from comun import CFG, TERMINOS_DOMINIO, coseno, norm, tokens


def _bm25_idf(n_docs, df):
    # BM25+ suave para no ir a negativo
    return math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))


class IndiceBM25:
    def __init__(self, items, k1=1.4, b=0.65):
        self.k1 = k1
        self.b = b
        self.items = items
        self.N = len(items)
        self.docs = []
        df = {}
        longitudes = []
        for it in items:
            tf = {}
            toks = tokens(it.get("texto", ""))
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            self.docs.append(tf)
            longitudes.append(len(toks) or 1)
            for t in tf:
                df[t] = df.get(t, 0) + 1
        self.avgdl = (sum(longitudes) / len(longitudes)) if longitudes else 1.0
        self.dl = longitudes
        self.idf = {t: _bm25_idf(self.N, c) for t, c in df.items()}

    def puntuar(self, consulta):
        q = tokens(consulta)
        if not q:
            return [0.0] * self.N
        scores = [0.0] * self.N
        k1, b = self.k1, self.b
        for i, tf in enumerate(self.docs):
            dl = self.dl[i]
            s = 0.0
            for t in q:
                if t not in tf:
                    continue
                idf = self.idf.get(t, 0.0)
                freq = tf[t]
                denom = freq + k1 * (1 - b + b * dl / self.avgdl)
                s += idf * (freq * (k1 + 1)) / denom
            scores[i] = s
        return scores


def _minmax(vals):
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        return [0.0] * len(vals)
    return [(v - lo) / (hi - lo) for v in vals]


def _solapamiento_lexico(consulta, texto):
    q = set(tokens(consulta))
    if not q:
        return 0
    t = set(tokens(texto))
    return len(q & t)


def buscar_hibrido(consulta, items, vecs, bm25, k=None, umbral=None, alpha=None):
    """Devuelve (aceptados, ranking_completo) donde cada uno es (score, item, meta)."""
    k = k or CFG["top_k"]
    umbral = CFG["umbral_relevancia"] if umbral is None else umbral
    alpha = CFG.get("hibrido_alpha", 0.58) if alpha is None else alpha
    min_lex = int(CFG.get("umbral_lexico", 1))
    qv = vecs
    if not items:
        return [], []
    cos = [coseno(qv, it["vec"]) for it in items]
    bm = bm25.puntuar(consulta)
    # fusionar sobre todos, luego filtrar
    cos_n = _minmax(cos)
    bm_n = _minmax(bm)
    ranking = []
    for i, it in enumerate(items):
        h = alpha * cos_n[i] + (1 - alpha) * bm_n[i]
        lex = _solapamiento_lexico(consulta, it.get("texto", ""))
        ranking.append({
            "h": h,
            "cos": cos[i],
            "bm25": bm[i],
            "lex": lex,
            "it": it,
        })
    ranking.sort(key=lambda x: (x["h"], x["cos"], x["bm25"]), reverse=True)
    qtoks = set(tokens(consulta))
    desconocidos = [t for t in qtoks if t not in bm25.idf and len(t) >= 4]
    aceptados = []
    for r in ranking:
        if len(aceptados) >= k:
            break
        if desconocidos:
            txtn = set(tokens(r["it"].get("texto", "")))
            if not any(t in txtn for t in desconocidos):
                continue
        if r["cos"] < umbral and r["bm25"] < 2.5:
            continue
        if r["lex"] < min_lex and r["cos"] < (umbral + 0.08):
            continue
        if r["lex"] == 0:
            continue
        aceptados.append(r)
    return aceptados, ranking[:12]


GENERICOS = {
    "proceso", "procesos", "sistema", "sistemas", "informacion", "informática",
    "reingenieria", "organizacion", "empresa", "negocio", "trabajo", "mejora",
}


def _contiene_termino(texto_norm, termino):
    return bool(re.search(
        r"(?<![a-z0-9])" + re.escape(termino) + r"(?![a-z0-9])", texto_norm))


def boost_literal(aceptados, items, terminos, idf=None, max_total=None):
    """Fragmentos que contienen un término clave RARO literal pasan el filtro
    aunque el puntaje semántico sea bajo (p. ej. 'Barbell' en una afirmación).
    'Raro' = df baja en el corpus (idf alto) o ausente del índice léxico."""
    k = max_total or (CFG["top_k"] + 2)
    if len(aceptados) >= k:
        return aceptados
    if idf is not None:
        desconocidos = [t for t in terminos if t not in idf and t not in GENERICOS]
        conocidos_dom = [t for t in terminos if t in idf and t in TERMINOS_DOMINIO]
        if desconocidos:
            # Si hay términos clave de dominio/códigos ausentes del libro (p. ej.
            # scrum, iso, 9001) o ningún término de dominio conocido en la
            # consulta, no forzar fragmentos por palabras secundarias.
            hay_dom_ausente = any(
                t in TERMINOS_DOMINIO or any(c.isdigit() for c in t)
                for t in desconocidos
            )
            if hay_dom_ausente or not conocidos_dom:
                hay_literal = any(
                    _contiene_termino(norm(it.get("texto", "")), t)
                    for it in items for t in desconocidos
                )
                if not hay_literal:
                    return aceptados
            else:
                # Hay un término de dominio conocido (p. ej. 'barbell' en una
                # frase con verbos coloquiales como 'insisto'/'confirmamelo'):
                # restringir el boost a los términos de dominio conocidos.
                terminos = conocidos_dom
    ya = {id(r["it"]) for r in aceptados}
    raros = []
    for t in terminos:
        if len(t) < 5 or t in GENERICOS:
            continue
        if idf is not None and t in idf and idf[t] < 3.0:
            continue  # término frecuente en el libro: no fuerza nada
        raros.append(t)
    if not raros:
        return aceptados
    salida = list(aceptados)
    for it in items:
        if len(salida) >= k:
            break
        if id(it) in ya:
            continue
        tn = norm(it.get("texto", ""))
        if any(_contiene_termino(tn, t) for t in raros):
            salida.append({"h": 0.45, "cos": 0.0, "bm25": 0.0,
                           "lex": 9, "it": it})
            ya.add(id(it))
    return salida


def buscar_extras(consulta, extras, k=3):
    if not extras:
        return []
    from comun import embeber
    qv = embeber([consulta])[0]
    bm = IndiceBM25(extras)
    acc, _ = buscar_hibrido(consulta, extras, qv, bm, k=k, umbral=0.28, alpha=0.5)
    return acc
