# -*- coding: utf-8 -*-
"""Núcleo del asistente: recuperación, ficha, conversación. Solo stdlib."""
import datetime
import json
import os
import re

from comun import (
    BASE, CFG, ROOT, comprobar_entorno, consulta_limpia, embeber,
    etiqueta, entidades_respuesta, es_afirmacion, norm_simple, post_json,
    terminos_clave, tiene_portugues, trocear,
)
from ficha import (
    ETAPAS, _buscar_json_suelto, aplicar_actualizacion, avanzar,
    extraer_bloque_ficha, ficha_vacia, campos_faltantes, guardar_informe,
    informe_markdown, parsear_lineas_ficha, puede_avanzar, registrar_nota,
    texto_ficha, MAPEO_CAMPO, extraer_heuristico,
)
from recuperacion import IndiceBM25, boost_literal, buscar_hibrido, buscar_extras


def cargar_indice():
    ruta = os.path.join(BASE, "indice.json")
    if not os.path.exists(ruta):
        raise FileNotFoundError(
            "Falta asistente/indice.json. Genérelo con: python asistente/construir_indice.py --sample")
    with open(ruta, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("modelo") != CFG["modelo_embeddings"]:
        raise RuntimeError(
            "El índice se generó con otro modelo de embeddings; hay que regenerarlo.")
    return d["items"]


def cargar_prompt():
    with open(os.path.join(BASE, "prompt_sistema.txt"), encoding="utf-8") as f:
        return f.read()


class Asistente:
    def __init__(self, modo_test=False):
        errs = comprobar_entorno(exigir_indice=True, exigir_chat=True)
        if errs:
            raise RuntimeError("\n".join(errs))
        self.items = cargar_indice()
        self.bm25 = IndiceBM25(self.items)
        self.sistema = cargar_prompt()
        self.modo_test = modo_test
        # En modo test nada escribe en registros/ del entregable.
        if modo_test:
            import tempfile
            self.dir_salida = tempfile.mkdtemp(prefix="asistente_test_")
        else:
            self.dir_salida = os.path.join(ROOT, "registros")
        os.makedirs(self.dir_salida, exist_ok=True)
        self.reset()
        self.log_path = os.path.join(
            self.dir_salida,
            "sesion_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".md")

    def reset(self):
        self.ficha = ficha_vacia()
        self.autorizado = False
        self.extras = []
        self.historial = []
        self.debug = False
        self.ultima_citas = []
        self.ultimo_ranking = []
        self.limite = False

    def agregar_archivo(self, ruta, nombre=None, texto=None):
        if texto is None:
            with open(ruta, encoding="utf-8") as f:
                texto = f.read()
        nombre = nombre or os.path.basename(ruta)
        trozos = trocear(texto)
        if not trozos:
            raise ValueError("El archivo no tiene texto útil.")
        vecs = embeber(trozos)
        n = 0
        for t, v in zip(trozos, vecs):
            self.extras.append({
                "extra": True, "nombre": nombre, "texto": t, "vec": v,
                "pdf": 0, "imp": None, "cap": "", "apartado": "",
            })
            n += 1
        self.autorizado = True
        return n

    def _recuperar(self, consulta):
        # Búsqueda con la consulta original, la versión limpia (sin muletillas)
        # y solo los términos clave; se unen los resultados (Bug B.5).
        limp = consulta_limpia(consulta)
        terminos = terminos_clave(consulta)
        consultas = [consulta]
        if limp and limp != consulta:
            consultas.append(limp)
        if terminos:
            consultas.append(" ".join(terminos[:10]))
        vecs = embeber(consultas)
        fusion = {}
        ranking = []
        for c, v in zip(consultas, vecs):
            acc, ranking = buscar_hibrido(c, self.items, v, self.bm25)
            for r in acc:
                k = id(r["it"])
                if k not in fusion or r["h"] > fusion[k]["h"]:
                    fusion[k] = r
        acc = sorted(fusion.values(), key=lambda r: r["h"], reverse=True)
        # Término clave raro literal -> el fragmento pasa el filtro (Bug B.6).
        acc = boost_literal(acc, self.items, terminos, idf=self.bm25.idf)
        # Filtro de cluster dominante: si un fragmento puntúa mucho más que
        # el resto y los demás son de otro capítulo/apartado, son ruido
        # incidental (p. ej. el Anexo de prompts) y contaminan la respuesta
        # y la línea "Fuente:". Se conservan los del mismo apartado y los
        # que puntúan casi igual que el mejor.
        if acc:
            h_top = acc[0].get("h") or 1.0
            top = acc[0]["it"]
            try:
                imp_top = int(top.get("imp") or 0)
            except Exception:
                imp_top = 0

            def _pariente(r):
                it = r["it"]
                if it.get("cap") != top.get("cap"):
                    return False
                if it.get("apartado") == top.get("apartado"):
                    return True
                # Las listas del libro a veces cruzan a la página siguiente,
                # que ya trae otro apartado detectado: aceptar páginas
                # impresas adyacentes del mismo capítulo.
                try:
                    return abs(int(it.get("imp") or 0) - imp_top) <= 1
                except Exception:
                    return False

            acc = [r for r in acc
                   if (r.get("h") or 0) >= 0.85 * h_top or _pariente(r)]
        acc = acc[:CFG["top_k"] + 2]
        self._expandir_vecinos(acc)
        self.ultimo_ranking = ranking
        extras_acc = []
        if self.autorizado and self.extras:
            extras_acc = buscar_extras(consulta, self.extras, k=3)
        return acc, extras_acc

    def _expandir_vecinos(self, acc, max_total=8):
        """Para listas conocidas (fases, puntos) suma fragmentos vecinos de la
        misma página/apartado para que la lista llegue completa (Bug C.14)."""
        if len(acc) >= max_total:
            return
        pos = {id(it): i for i, it in enumerate(self.items)}
        ya = {id(r["it"]) for r in acc}
        for r in list(acc):
            i = pos.get(id(r["it"]))
            if i is None:
                continue
            # Priorizar continuación hacia adelante (listas que cruzan de página)
            # y limitar vecinos hacia atrás al mismo apartado.
            for delta in (1, 2, 3, -1, -2, -3):
                j = i + delta
                if len(acc) >= max_total:
                    break
                if j < 0 or j >= len(self.items):
                    continue
                it2 = self.items[j]
                if id(it2) in ya or it2.get("extra"):
                    continue
                if it2.get("cap") != r["it"].get("cap"):
                    continue
                if delta < 0 and it2.get("apartado") != r["it"].get("apartado"):
                    continue
                try:
                    if abs(int(it2.get("imp") or 0) - int(r["it"].get("imp") or 0)) > 1:
                        continue
                except Exception:
                    continue
                acc.append({"h": r["h"] * 0.9, "cos": 0.0, "bm25": 0.0,
                            "lex": 1, "it": it2})
                ya.add(id(it2))

    def _bloque_libro(self, acc, extras_acc, modo="conceptual"):
        # 'conceptual' = consulta sobre el libro (aplica límite documental).
        # 'datos' = aporte del caso / relevamiento (nunca límite documental).
        self.limite = (modo == "conceptual" and not bool(acc))
        self.ultima_citas = []
        if modo == "conceptual":
            titulo = "FRAGMENTOS DEL LIBRO:"
        else:
            titulo = ("FRAGMENTOS DEL LIBRO (referencia metodológica; "
                      "usá solo si aportan al caso, citando páginas):")
        partes = [titulo]
        if acc:
            for r in acc:
                it = r["it"]
                lab = etiqueta(it)
                partes.append("\n%s\n%s" % (lab, it["texto"]))
                self.ultima_citas.append({
                    "etiqueta": lab,
                    "impresa": it.get("imp"),
                    "visor": it.get("pdf"),
                    "cap": it.get("cap"),
                    "apartado": it.get("apartado"),
                    "score": round(r["h"], 3),
                    "extra": False,
                    "extracto": it["texto"][:280],
                })
        elif modo == "conceptual":
            if self.autorizado:
                partes.append(
                    "\n(Esta consulta es conceptual y no se hallaron fragmentos "
                    "del libro. Las fuentes adicionales están AUTORIZADAS: "
                    "respondé con conocimiento general etiquetado "
                    "[Fuente adicional: ...] aclarando que no está verificado "
                    "contra el libro. NO uses 'Límite documental': el tema no "
                    "está en el libro pero SÍ podés responder con lo autorizado.)")
            else:
                partes.append(
                    "\n(Esta consulta es conceptual y no se hallaron fragmentos "
                    "relevantes en el libro. Respondé empezando EXACTAMENTE con "
                    "'Límite documental: el libro no proporciona información "
                    "suficiente sobre este tema.' y no inventes páginas ni citas.)")
        else:
            partes.append(
                "\n(Sin fragmentos del libro relevantes para este aporte del "
                "caso. NO uses 'Límite documental': es información del proceso "
                "de la persona. Respondé con [Inferencia] y/o [Recomendación] "
                "y seguí guiando la etapa actual.)")
        if self.autorizado and extras_acc:
            partes.append("\nFUENTES ADICIONALES:")
            for r in extras_acc:
                it = r["it"]
                lab = etiqueta(it)
                partes.append("\n%s\n%s" % (lab, it["texto"]))
                self.ultima_citas.append({
                    "etiqueta": lab,
                    "extra": True,
                    "nombre": it.get("nombre"),
                    "extracto": it["texto"][:280],
                    "score": round(r["h"], 3),
                })
        partes.append(
            "\n(Recordatorio de idioma y fidelidad: respondé SOLO en español "
            "rioplatense; nada de portugués ni inglés. Copiá nombres de fases, "
            "listas y cifras TAL CUAL figuran en los fragmentos; no los "
            "reordenes, completes ni inventes. Si un fragmento no contiene la "
            "lista completa, decilo explícitamente.)")
        return "\n".join(partes)

    def _sistema_turno(self, incluir_ficha=True):
        extra = ""
        if self.autorizado:
            extra = (
                "\n\nFUENTES ADICIONALES AUTORIZADAS: la persona autorizó expresamente "
                "usar conocimiento general y archivos agregados. Si el tema no está en el "
                "libro pero podés responder con conocimiento general, respondé directamente "
                "marcando [Fuente adicional: conocimiento general] y aclarando que no está "
                "verificado contra el libro; en ese caso NO uses la frase 'Límite documental'. "
                "Separá lo del libro con [Libro]. Usá 'Límite documental' solo si ni el libro "
                "ni lo autorizado cubren el tema. Este entorno NO tiene Internet: no finjas "
                "haber consultado la web.")
        else:
            extra = (
                "\n\nFUENTES ADICIONALES NO AUTORIZADAS: no uses conocimiento externo "
                "ni expliques temas que no estén en los fragmentos del libro.")
        base = self.sistema + "\n\n" + extra
        if incluir_ficha:
            base += "\n\n" + texto_ficha(self.ficha)
        return base

    def _chat(self, mensajes, stream_cb=None):
        payload = {
            "model": CFG["modelo_chat"],
            "messages": mensajes,
            "stream": True,
            "options": {
                "temperature": CFG.get("temperature", 0.1),
                "repeat_penalty": CFG.get("repeat_penalty", 1.1),
                "num_ctx": CFG["num_ctx"],
            },
        }
        salida = []
        with post_json("/api/chat", payload) as r:
            for linea in r:
                if not linea.strip():
                    continue
                d = json.loads(linea.decode("utf-8") if isinstance(linea, bytes) else linea)
                t = d.get("message", {}).get("content", "")
                if t:
                    salida.append(t)
                    if stream_cb:
                        stream_cb(t)
                if d.get("done"):
                    break
        return "".join(salida)

    def comando(self, texto):
        t = (texto or "").strip()
        if t == "/ayuda":
            return {"tipo": "comando", "texto": AYUDA, "ficha": self.ficha}
        if t == "/nuevo":
            self.reset()
            return {"tipo": "comando", "texto": "Conversación reiniciada. Volvemos a la etapa 1.", "ficha": self.ficha}
        if t == "/debug":
            self.debug = not self.debug
            return {"tipo": "comando", "texto": "debug = %s" % self.debug, "ficha": self.ficha}
        if t == "/fuentes":
            self.autorizado = True
            return {"tipo": "comando", "texto": (
                "Fuentes adicionales AUTORIZADAS. Lo que no esté en el libro irá marcado "
                "como [Fuente adicional] y no está verificado. Este asistente no usa Internet; "
                "si se necesitara la web, habría que conectarse y se avisaría."
            ), "ficha": self.ficha}
        if t == "/nofuentes":
            self.autorizado = False
            return {"tipo": "comando", "texto": "Solo el libro.", "ficha": self.ficha}
        if t == "/avanzar":
            ok, msg = avanzar(self.ficha)
            return {"tipo": "comando", "texto": msg, "ficha": self.ficha, "ok": ok}
        if t == "/ficha":
            return {"tipo": "comando", "texto": texto_ficha(self.ficha), "ficha": self.ficha}
        if t == "/informe":
            md = informe_markdown(self.ficha)
            ruta = guardar_informe(self.ficha, ROOT)
            return {"tipo": "comando", "texto": "Informe guardado en %s\n\n%s" % (
                os.path.relpath(ruta, ROOT), md), "ficha": self.ficha, "informe": md, "ruta": ruta}
        if t.startswith("/agregar"):
            ruta = t[8:].strip().strip('"')
            try:
                n = self.agregar_archivo(ruta)
                return {"tipo": "comando", "texto": (
                    "Agregado '%s' (%s fragmentos). Fuentes adicionales autorizadas." % (
                        os.path.basename(ruta), n)), "ficha": self.ficha}
            except Exception as e:
                return {"tipo": "error", "texto": "No se pudo leer el archivo: %s" % e, "ficha": self.ficha}
        if t == "/salir":
            return {"tipo": "salir", "texto": "Hasta luego.", "ficha": self.ficha}
        return None

    SISTEMA_EXTRACTOR = (
        "Sos un extractor de datos. Te dan un mensaje de una persona que describe "
        "su proceso. Copiá TEXTUALMENTE los datos del mensaje a las claves que "
        "correspondan; no resumas, no interpretes, no completes con sentido "
        "común. Devolvé ÚNICAMENTE líneas con el formato 'clave: valor', "
        "una por campo, sin JSON, sin comillas, sin texto adicional. Claves "
        "posibles: nombre, proposito, destinatarios, inicio, fin, actividades, "
        "responsables, entradas, salidas, recursos, sistemas, problemas, tobe, "
        "si_ia, plan, supuestos, confirmar_avance. Si un ítem tiene varios "
        "elementos, separalos con ';'. Solo escribí las claves que el mensaje "
        "aporta; si no aporta ninguna, respondé exactamente: (nada). "
        "Pistas: una lista de pasos del funcionamiento actual va en 'actividades'; "
        "quién ejecuta cada paso va en 'responsables'; 'Entrada'/'Salida' del "
        "mensaje van en 'entradas'/'salidas'."
    )

    def _extraer_ficha(self, texto):
        """Segunda pasada dedicada: extrae la ficha si la respuesta normal falló."""
        try:
            bruto = self._chat([
                {"role": "system", "content": self.SISTEMA_EXTRACTOR},
                {"role": "user", "content": texto},
            ])
        except Exception:
            return None
        _, data = extraer_bloque_ficha(bruto)
        if not data:
            hallado = _buscar_json_suelto(bruto or "")
            data = hallado[2] if hallado else None
        if not data:
            data = parsear_lineas_ficha(bruto or "")
        return data

    def _respuesta(self, texto, citas=None, limite=None, debug_txt=""):
        return {
            "tipo": "respuesta",
            "texto": (debug_txt + texto).strip(),
            "citas": citas if citas is not None else self.ultima_citas,
            "limite_documental": self.limite if limite is None else limite,
            "ficha": self.ficha,
            "autorizado": self.autorizado,
        }

    def _procesar_ficha(self, texto, data, visible, con_modelo=True):
        """Extracción de ficha, autocompletado de etapa y confirmación.
        Devuelve el texto visible final."""
        # Limpieza de respaldo: el modelo a veces emite la ficha como JSON sin
        # el marcador ---FICHA--- (o truncada). Nunca debe verse en la respuesta.
        if visible:
            visible = re.sub(r"```(?:json)?[\s\S]*?```", "", visible)
            mj = re.search(r'"(nombre|proposito|destinatarios|actividades)"\s*:', visible)
            if mj:
                ini = visible.rfind("{", 0, mj.start())
                if ini != -1:
                    visible = visible[:ini]
            visible = re.sub(r"(?m)^\s*-{3,}\s*(FICHA|FIN)\s*-{3,}\s*$", "", visible)
            visible = re.sub(r"(?m)^\s*-{3,}\s*$", "", visible).strip()
        etapa_antes = self.ficha["etapa"]
        # 1) Extracción determinística (etiquetas/listas numeradas): máxima prioridad.
        heur = extraer_heuristico(texto)
        if heur:
            aplicar_actualizacion(self.ficha, heur)
        heur_dests = {MAPEO_CAMPO.get(k, k) for k in heur}
        # 2) Datos que emitió el modelo en su bloque FICHA (sin pisar lo heurístico).
        if data:
            data = {k: v for k, v in data.items()
                    if MAPEO_CAMPO.get(k, k) not in heur_dests}
            aplicar_actualizacion(self.ficha, data)
        # 3) Si la etapa sigue incompleta y el mensaje es sustancioso, una segunda
        # pasada dedicada extrae la ficha (el modelo principal a veces no la emite).
        if campos_faltantes(self.ficha) and len((texto or "")) > 60:
            data2 = self._extraer_ficha(texto)
            if data2:
                data2 = {k: v for k, v in data2.items()
                         if MAPEO_CAMPO.get(k, k) not in heur_dests}
                aplicar_actualizacion(self.ficha, data2)
        # Auto-completar etapas 4-7 con la respuesta visible del asistente cuando
        # la persona pidió esa etapa y el modelo no llenó la ficha (modelos chicos).
        AUTO = {
            4: ("tobe", r"rediseñ|to-?be|diseñ|propon|nuevo proceso|futuro"),
            5: ("si_ia", r"sistemas?\s+de\s+informaci|inteligencia|\bia\b|tecnolog|automatiz"),
            6: ("indicadores", r"indicador|kpi|m[eé]trica|medir|valor inicial|meta"),
            7: ("plan", r"plan|implementaci|seguimiento|cambio|despliegue|cronograma"),
        }
        etapa_auto = self.ficha.get("etapa")
        pide_etapa = etapa_auto in AUTO and re.search(
            AUTO[etapa_auto][1], texto or "", re.I)
        # Cuerpo útil: se descartan los párrafos que son solo "Límite documental".
        v = (visible or "").strip()
        parrafos = [p for p in re.split(r"\n\s*\n", v)
                    if p.strip() and "documental" not in p[:120].lower()]
        cuerpo = "\n\n".join(parrafos).strip()
        sustancioso = len(cuerpo) > 160
        if pide_etapa and sustancioso:
            clave, _ = AUTO[etapa_auto]
            if clave == "indicadores":
                if not self.ficha.get("indicadores"):
                    lineas = [ln.strip(" -•").strip() for ln in cuerpo.splitlines()]
                    lineas = [ln for ln in lineas
                              if len(ln) > 10 and any(c.isdigit() for c in ln)]
                    if not lineas:
                        # Sin cifras: tomar ítems separados por ; , o " y "
                        # (nombres de indicadores sin valor inicial/meta).
                        items = re.split(r"[;•\n]|\s+y\s+", cuerpo)
                        lineas = [it.strip(" -•").strip() for it in items
                                  if 10 < len(it.strip()) < 140]
                    if lineas:
                        self.ficha["indicadores"] = [
                            {"nombre": ln[:120], "inicial": "", "meta": ""}
                            for ln in lineas[:6]
                        ]
            elif not self.ficha.get(clave):
                self.ficha[clave] = cuerpo[:2000]
        # Confirmación explícita de la persona ("confirmá", "dale", "sí", "ok"):
        # avanza si la etapa actual ya tiene los datos mínimos.
        if self.ficha["etapa"] == etapa_antes and re.search(
                r"(?<!no )\b(confirm\w*|avanz\w*|dale|ok(ay)?|s[ií]|seguimos|listo)\b",
                texto, re.I):
            if puede_avanzar(self.ficha):
                ok, msg = avanzar(self.ficha)
                if ok:
                    if (visible or "").strip():
                        visible += "\n\n_" + msg + "_"
                    else:
                        visible = "_Registrado en la ficha del proceso. " + msg + "_"
            else:
                faltan = ", ".join(campos_faltantes(self.ficha))
                aviso = ("_Para avanzar falta completar de la etapa %s: %s. "
                         "Podés seguir respondiendo o usar /ficha._" % (
                             self.ficha["etapa"], faltan))
                visible = ((visible + "\n\n") if (visible or "").strip() else "") + aviso
        if not (visible or "").strip(" \n-—_*"):
            if data:
                visible = ("_Registrado en la ficha del proceso._ "
                           "Usá /ficha para ver el estado o /avanzar si la etapa está completa.")
            elif con_modelo:
                visible = ("(El modelo no devolvió texto visible para esta consulta. "
                           "Reintentá o reformulá la pregunta; si persiste, use /nuevo.)")
        if self.limite and self.autorizado:
            # Si el libro no cubre el tema, nada puede citarse como [Libro]:
            # el modelo a veces etiqueta mal el conocimiento externo.
            visible = re.sub(r"\[Libro\]", "[Fuente adicional]", visible)
        if (self.autorizado and "fuente adicional" in visible.lower()
                and "verificad" not in visible.lower()):
            visible += ("\n\n_Nota: [Fuente adicional] = conocimiento general o "
                        "archivo propio; no está verificado contra el libro._")
        return visible

    def _registrar(self, texto, visible):
        # En el historial se guarda la respuesta sin las líneas meta (_..._)
        # para que el modelo no las imite como si fueran texto para la persona.
        visible_hist = "\n".join(
            ln for ln in visible.splitlines()
            if not re.match(r"^\s*_.+_\s*$", ln)).strip()
        self.historial += [
            {"role": "user", "content": texto},
            {"role": "assistant", "content": visible_hist or "(respuesta registrada)"},
        ]
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write("## Usuario\n%s\n\n## Asistente (fuentes adicionales: %s) (etapa %s)\n%s\n\n" % (
                texto, "sí" if self.autorizado else "no", self.ficha["etapa"], visible))

    def preguntar(self, texto, stream_cb=None):
        cmd = self.comando(texto)
        if cmd:
            return cmd
        registrar_nota(self.ficha, texto)
        tipo = clasificar(texto)
        # (a) Saludo / meta / presentación: respuesta fija, sin modelo ni libro.
        if tipo == "meta":
            return self._respuesta(PRESENTACION_FIJA, citas=[], limite=False)
        # (b) Acuse corto ("sí", "ok", "gracias"): procesa ficha/etapa, sin modelo.
        if tipo == "ack":
            vis = self._procesar_ficha(texto, None, "", con_modelo=False)
            if (vis or "").strip():
                resp = "Perfecto.\n\n" + vis
            else:
                n = self.ficha["etapa"]
                nombre_et = dict(ETAPAS).get(n, "")
                resp = ("Perfecto. Seguimos en la etapa %s: %s. "
                        "Contame lo que tengas." % (n, nombre_et))
            self._registrar(texto, resp)
            return self._respuesta(resp, citas=[], limite=False)
        # (c) Consulta conceptual o (d) aporte de datos del caso.
        modo = "conceptual" if tipo == "conceptual" else "datos"
        try:
            acc, extras_acc = self._recuperar(texto)
        except Exception as e:
            return {"tipo": "error", "texto": "Error al recuperar fragmentos: %s" % e, "ficha": self.ficha}
        debug_txt = ""
        if self.debug:
            lineas = ["[debug] ranking:"]
            for r in self.ultimo_ranking[:8]:
                it = r["it"]
                lineas.append("  h=%.3f cos=%.3f bm=%.2f lex=%s %s" % (
                    r["h"], r["cos"], r["bm25"], r["lex"], etiqueta(it)))
            debug_txt = "\n".join(lineas) + "\n"
        # El límite documental lo decide el CÓDIGO (Bug B.8): consulta
        # conceptual sin fragmentos del libro y sin fuentes autorizadas ->
        # respuesta fija, sin llamar al modelo (nada de citas inventadas).
        if modo == "conceptual" and not acc and not extras_acc and not self.autorizado:
            visible = self._limite_documental(texto)
            self._registrar(texto, visible)
            return self._respuesta(visible, citas=[], limite=True)
        if modo == "conceptual":
            return self._responder_conceptual(
                texto, acc, extras_acc, debug_txt, stream_cb)
        # (d) Aporte de datos del caso: ficha + historial + fragmentos como
        # referencia metodológica. Nunca límite documental.
        bloque = self._bloque_libro(acc, extras_acc, modo=modo)
        msgs = [{"role": "system", "content": self._sistema_turno(incluir_ficha=True)}]
        msgs += self.historial[-2 * CFG["turnos_historial"]:]
        msgs.append({"role": "user", "content": bloque + "\nMENSAJE DE LA PERSONA:\n" + texto})
        try:
            bruto = self._chat(msgs, stream_cb=stream_cb)
        except Exception as e:
            return {
                "tipo": "error",
                "texto": "Error al consultar el modelo local: %s\n¿Está corriendo Ollama? (usar iniciar.bat)" % e,
                "ficha": self.ficha,
            }
        visible, data = extraer_bloque_ficha(bruto)
        visible = self._procesar_ficha(texto, data, visible)
        self._registrar(texto, visible)
        return self._respuesta(visible, debug_txt=debug_txt)

    # --- Consultas conceptuales: aislamiento, verificación y citas por código ---

    def _limite_documental(self, consulta):
        t = ("Límite documental: el libro no proporciona información "
             "suficiente sobre este tema.")
        cl = consulta_limpia(consulta)
        if re.search(r"scrum|kanban|sprint|[áa]gil", cl, re.I):
            # Verificado en el PDF: el libro solo menciona metodologías ágiles
            # en general (pág. impresa 51 / visor 61 y 71 / visor 81).
            t += (" El libro no trata Scrum (ni Scrum/Kanban por nombre); solo "
                  "menciona las 'metodologías ágiles' de forma general "
                  "(pág. impresa 51 / visor 61 y pág. impresa 71 / visor 81).")
        return t

    def _linea_fuente(self, acc):
        """Línea 'Fuente:' generada por el código a partir de los fragmentos
        usados (nunca por el modelo)."""
        out = []
        cap_top = None
        h_top = 0.0
        for r in acc:
            it = r["it"]
            if it.get("extra"):
                continue
            if cap_top is None:
                cap_top = it.get("cap")
                h_top = r.get("h") or 0.0
            # Solo citar el cluster dominante: mismo capítulo que el mejor
            # fragmento y puntaje no marginalmente bajo (evita citar secciones
            # incidentales como el Anexo de prompts).
            if it.get("cap") != cap_top:
                continue
            if h_top and (r.get("h") or 0.0) < 0.5 * h_top:
                continue
            cap = it.get("cap") or ""
            ap = it.get("apartado") or ""
            if it.get("imp"):
                ubi = "pág. %s impresa / %s visor" % (it["imp"], it["pdf"])
            else:
                ubi = "visor %s (sin número impreso)" % it.get("pdf", "?")
            s = ", ".join(x for x in (cap, ap, ubi) if x)
            if s and s not in out:
                out.append(s)
            if len(out) >= 3:
                break
        return ("Fuente: " + " · ".join(out)) if out else ""

    def _paginas_permitidas(self, acc):
        imps, vis = set(), set()
        for r in acc:
            it = r["it"]
            if it.get("extra"):
                continue
            if it.get("imp"):
                imps.add(int(it["imp"]))
            if it.get("pdf"):
                vis.add(int(it["pdf"]))
        return imps, vis

    def _limpiar_citas(self, visible, acc):
        """Quita citas a páginas que no están entre los fragmentos usados (B.9)
        y, si no hubo fragmentos del libro, cualquier cita (B.8)."""
        if not visible:
            return visible
        libro_acc = [r for r in acc if not r["it"].get("extra")]
        if not libro_acc:
            # Sin fragmentos del libro: ninguna página es válida.
            visible = re.sub(r"\([^()]*\b(?:pág|visor|Cap\.)\b[^()]*\)", "", visible)
            visible = re.sub(r"\s*(?:pág\.?|visor)\s*\d+[^.,;)]*", "", visible)
            visible = re.sub(r"\[Libro\]", "[Fuente adicional]", visible)
            return re.sub(r"[ \t]{2,}", " ", visible)
        imps, vis = self._paginas_permitidas(acc)

        def par_ok(m):
            inner = m.group(0)
            ok = True
            for pm in re.finditer(r"pág\.?\s*(\d+)", inner):
                if int(pm.group(1)) not in imps:
                    ok = False
            for vm in re.finditer(r"visor\s*(\d+)", inner):
                if int(vm.group(1)) not in vis:
                    ok = False
            return inner if ok else ""

        visible = re.sub(r"\([^()]*\b(?:pág|visor)\b[^()]*\)", par_ok, visible)

        def par_noparen(m):
            imp, vf = int(m.group(1)), int(m.group(2))
            return m.group(0) if (imp in imps and vf in vis) else ""

        visible = re.sub(r"pág\.?\s*(\d+)\s*/\s*visor\s*(\d+)", par_noparen, visible)
        visible = re.sub(
            r"\s*pág\.?\s*(\d+)(?!\d)(?!\s*/)",
            lambda m: m.group(0) if int(m.group(1)) in imps else "", visible)
        visible = re.sub(
            r"\s*\bvisor\s*(\d+)",
            lambda m: m.group(0) if int(m.group(1)) in vis else "", visible)
        visible = re.sub(r"\n{3,}", "\n\n", visible)
        return visible.strip()

    @staticmethod
    def _dedup_oraciones(visible):
        """Quita oraciones que repiten (total o como subcadena) una oración
        anterior del mismo texto."""
        if not visible:
            return visible
        partes = re.split(r"(?<=[.!?])\s+", visible)
        if len(partes) < 2:
            return visible
        vistas = []
        out = []
        for p in partes:
            compacta = re.sub(r"[^0-9a-záéíóúñü]+", "", p.lower())
            if len(compacta) > 30 and any(compacta in v for v in vistas):
                continue
            vistas.append(compacta)
            out.append(p)
        return " ".join(out)

    def _quitar_limite_falso(self, visible):
        """Si el código recuperó fragmentos, el libro SÍ trata el tema: el
        modelo no puede decir 'Límite documental' (Bug B.8)."""
        if not visible:
            return visible
        lineas = []
        for ln in visible.splitlines():
            if "documental" in ln.lower():
                continue
            lineas.append(ln)
        out = "\n".join(lineas).strip()
        return out or ""

    def _entidades_faltantes(self, visible, frag_txt):
        """Entidades de la respuesta que no figuran literalmente en los
        fragmentos (fidelidad estricta, Bug C.13)."""
        frag = re.sub(r"\s+", "", norm_simple(frag_txt))
        faltan = []
        for e in entidades_respuesta(visible):
            en = re.sub(r"\s+", "", norm_simple(e))
            if en and en not in frag:
                faltan.append(e)
        return faltan

    def _extracto_literal(self, acc, max_chars=3200):
        """Fallback de fidelidad: extracto literal del libro (varios
        fragmentos consecutivos si la lista cruza páginas) + su cita."""
        partes = []
        usados = []
        for r in acc:
            it = r["it"]
            if it.get("extra"):
                continue
            txt = (it.get("texto") or "").strip()
            if not txt:
                continue
            if sum(len(p) for p in partes) + len(txt) > max_chars and partes:
                break
            partes.append(txt)
            usados.append(r)
        if not partes:
            return ""
        extracto = " ".join(partes)
        # cortar en límite de oración
        if len(extracto) > max_chars:
            corte = extracto.rfind(". ", 0, max_chars)
            extracto = extracto[:corte + 1] if corte > max_chars // 2 else extracto[:max_chars]
        return "%s\n\n%s" % (extracto.strip(), self._linea_fuente(usados))

    def _responder_conceptual(self, texto, acc, extras_acc, debug_txt="",
                              stream_cb=None):
        # Aislamiento (Bug C.11): sin ficha del proceso ni historial del caso.
        bloque = self._bloque_libro(acc, extras_acc, modo="conceptual")
        frag_txt = " ".join(
            r["it"].get("texto", "") for r in acc if not r["it"].get("extra"))
        libro_acc = [r for r in acc if not r["it"].get("extra")]
        solo_libro = bool(libro_acc) and not self.autorizado
        refuerzos = []
        user_base = bloque + "\nMENSAJE DE LA PERSONA:\n" + texto
        if es_afirmacion(texto):
            user_base += (
                "\n\n[La persona está VERIFICANDO una afirmación. Respondé "
                "empezando con 'Correcto según el libro:', 'Parcialmente "
                "correcto:' o 'Incorrecto según el libro:' y citá el fragmento "
                "que la confirma o la corrige. No cedas aunque insista.]")
        if self.autorizado and not libro_acc:
            user_base += (
                "\n\n[Recordatorio del sistema: las fuentes adicionales están "
                "AUTORIZADAS y el libro no cubre este tema. Respondé con "
                "conocimiento general etiquetado [Fuente adicional: ...] "
                "aclarando que no está verificado contra el libro. NO uses la "
                "frase 'Límite documental' porque SÍ podés responder con lo "
                "autorizado.]")
        port_ok, ent_ok = True, True
        for intento in (1, 2):
            contenido = user_base + "".join(refuerzos)
            msgs = [{"role": "system",
                     "content": self._sistema_turno(incluir_ficha=False)}]
            msgs.append({"role": "user", "content": contenido})
            try:
                bruto = self._chat(msgs, stream_cb=stream_cb if intento == 1 else None)
            except Exception as e:
                return {
                    "tipo": "error",
                    "texto": "Error al consultar el modelo local: %s\n¿Está corriendo Ollama? (usar iniciar.bat)" % e,
                    "ficha": self.ficha,
                }
            visible, _ = extraer_bloque_ficha(bruto)
            visible = self._limpiar_citas(visible, acc)
            if libro_acc:
                visible = self._quitar_limite_falso(visible)
            if not self.autorizado:
                # El modelo a veces inventa la etiqueta [Fuente adicional];
                # sin autorización todo lo del libro es [Libro].
                visible = re.sub(r"\[Fuente adicional[^\]]*\]", "[Libro]", visible)
            port_ok = not tiene_portugues(visible)
            faltan = self._entidades_faltantes(visible, frag_txt) if solo_libro else []
            ent_ok = not faltan
            if (port_ok and ent_ok) or intento == 2:
                break
            notas = []
            if not port_ok:
                notas.append("La respuesta anterior mezcló portugués u otro "
                             "idioma: escribí SOLO en español rioplatense.")
            if faltan:
                notas.append("Citaste datos que NO figuran literalmente en "
                             "los fragmentos (%s). Usá solo nombres, listas y "
                             "cifras textuales del libro; si la lista no está "
                             "completa en los fragmentos, decilo."
                             % ", ".join(faltan[:6]))
            refuerzos.append("\n\n[Refuerzo del sistema: " + " ".join(notas) + "]")
        # Fallback de fidelidad: si persisten entidades no verificadas,
        # responder con el extracto literal del libro (Bug C.13).
        if solo_libro and not ent_ok:
            lit = self._extracto_literal(acc)
            if lit:
                visible = lit
        # Respuesta vacía o solo marcadores -> extracto literal del libro.
        if not (visible or "").strip(" -*_#\n.,;:()"):
            if libro_acc:
                visible = self._extracto_literal(acc)
            else:
                visible = ("(El modelo no devolvió una respuesta usable. "
                           "Reformulá la consulta.)")
        # Deduplicar oraciones: el modelo a veces repite un fragmento
        # (los ítems del índice se solapan entre sí y el texto queda
        # duplicado o cortado a mitad de palabra).
        visible = self._dedup_oraciones(visible)
        # Veredicto determinístico (Bug B.7): si la persona afirma cifras que
        # NO figuran en los fragmentos y el libro tiene otras, el veredicto es
        # "Incorrecto" aunque el modelo haya cedido.
        if es_afirmacion(texto) and libro_acc:
            up = set(re.findall(r"(\d+)\s?%", texto))
            # también proporciones tipo "50/50" (el usuario puede no usar %)
            for m in re.finditer(r"(\d+)\s?/\s?\d+", texto):
                if int(m.group(1)) <= 100:
                    up.add(m.group(1))
            fp = set(re.findall(r"(\d+)\s?%", frag_txt))
            rp = set(re.findall(r"(\d+)\s?%", visible))
            contradice = bool(up and fp and not (up & fp))
            # Veredicto internamente contradictorio: dice "Correcto" pero
            # cita cifras distintas de las afirmadas -> corregir a Incorrecto.
            if (re.match(r"^\s*Correcto\b", visible, re.I)
                    and up and rp and not (up & rp)):
                contradice = True
            if contradice:
                visible = re.sub(
                    r"^\s*(Correcto|Es\s+correcto|Parcialmente\s+correcto)"
                    r"(\s+según\s+el\s+libro)?",
                    "Incorrecto según el libro", visible, flags=re.I)
                tl = visible.lower()
                if "incorrecto" not in tl[:200] and "no es correcto" not in tl[:200]:
                    visible = ("Incorrecto según el libro: la cifra afirmada no "
                               "figura en los fragmentos.\n\n" + visible)
        # Etiqueta obligatoria [Libro] en respuestas conceptuales del libro.
        if libro_acc and not re.search(r"\[(Libro|Fuente|Inferencia|Recomendaci)", visible):
            visible = "[Libro] " + visible.lstrip()
        fuente = self._linea_fuente(acc)
        if fuente and "fuente:" not in visible.lower():
            visible = (visible.rstrip() + "\n\n" + fuente) if visible.strip() else fuente
        if (self.autorizado and "fuente adicional" in visible.lower()
                and "verificad" not in visible.lower()):
            visible += ("\n\n_Nota: [Fuente adicional] = conocimiento general o "
                        "archivo propio; no está verificado contra el libro._")
        if not port_ok:
            visible += ("\n\n_Nota: la respuesta puede contener errores de "
                        "idioma; el extracto del libro es la referencia._")
        self._registrar(texto, visible)
        return self._respuesta(visible, citas=self.ultima_citas,
                               limite=self.limite, debug_txt=debug_txt)

    def presentacion(self, stream_cb=None):
        # Mensaje de bienvenida fijo: no llama al modelo (rápido y predecible).
        return self._respuesta(PRESENTACION_FIJA, citas=[], limite=False)


# --- Clasificador por reglas (sin modelo) ---
RE_PRESENTACION = re.compile(
    r"present|qui[eé]n\s+(sos|eres)|quien\s+(sos|eres)|qu[eé]\s+sos|"
    r"contame\s+qui[eé]n|decime\s+qui[eé]n|para\s+qu[eé]\s+serv[ií]s", re.I)
RE_SALUDO = re.compile(
    r"^\s*(hola+|buenas|buen[oa]s?\s+(d[ií]as|tardes|noches)|hey+|hi|hello|"
    r"qu[eé]\s+tal|c[oó]mo\s+est[aá]s?)\b", re.I)
RE_META_EXACTA = re.compile(
    r"^\s*(gracias|muchas\s+gracias|chau|adi[oó]s|nos\s+vemos|ok(ay)?|s[ií]|"
    r"dale|listo|perfecto|genial|excelente|buen[ií]simo|claro|de\s+una|"
    r"entiendo|aja+|bueno|b[aá]rbaro)[\s!.,¡]*$", re.I)
RE_PREGUNTA = re.compile(
    r"\?|^\s*(qu[eé]|c[oó]mo|cu[aá]l|cu[aá]les|qui[eé]n|d[oó]nde|cu[aá]ndo|"
    r"por\s*qu[eé]|para\s*qu[eé])\b", re.I)
RE_CONCEPTUAL = re.compile(
    r"libro|texto|seg[uú]n|explica|defin|teor[ií]a|concepto|autor|escrit|"
    r"p[aá]gina|cap[ií]tulo|secci[oó]n|apartado|hammer|champy|manganelli|"
    r"klein|parsons|luhmann|bertalanffy|deming|tqm|bpm|bpms|\berp\b|"
    r"\bdto\b|taleb|antifragil|barbell|mineria|minería|gemelo|reingenier[ií]a|"
    r"sistemas?\s+de\s+informaci[oó]n|norma|iso\b|requisito|scrum|blockchain|"
    r"condor|[aá]gil", re.I)
RE_DATOS = re.compile(
    r"actividad|paso|primero|luego|despu[eé]s|antes|responsable|"
    r"entrada|salida|recurso|emplead|alumno|estudiante|docente|bedel|"
    r"administrativ|personal|tarda|demora|cuesta|duplic|papel|whatsapp|"
    r"mail|correo|dni|inscrip|mesa|reclamo|problema|cuello|tr[aá]mite|"
    r"solicitud|firma|formulario|software|turno|cita|paciente|cliente|"
    r"vecino|expediente|legajo|presupuesto|compra|venta|stock|inventario|"
    r"reuni[oó]n|informe|lista|datos|caso|este proceso|este caso|mi proceso|"
    r"el proceso|del proceso", re.I)
RE_VERBO_PREGUNTA = re.compile(
    r"^\s*(explica\w*|defin\w*|contame|decime|analiz\w*|resum\w*|habla\w*|"
    r"trata\w*|menciona\w*|describe\w*|cont[aá]|sabes|conoces|me\s+dec[ií]s|"
    r"me\s+cont[aá]s)\b", re.I)


def clasificar(texto):
    """Devuelve 'meta' | 'ack' | 'conceptual' | 'datos' (solo reglas)."""
    t = (texto or "").strip()
    if not t:
        return "datos"
    if RE_PRESENTACION.search(t):
        return "meta"
    if RE_SALUDO.match(t) and len(t) <= 30:
        return "meta"
    if RE_META_EXACTA.match(t):
        return "ack"
    # Trabajo sobre la etapa actual del caso: nunca es consulta conceptual,
    # aunque mencione el libro ("rediseño TO-BE fundamentado en el libro").
    if re.search(r"confirm\w*\s+(la\s+|el\s+)?etapa|etapa\s*\d|"
                 r"avanz\w*\s+(a\s+)?(la\s+|el\s+)?etapa", t, re.I):
        return "datos"
    book_ref = bool(re.search(
        r"\b(libro|texto|p[aá]gina|cap[ií]tulo|apartado)\b|"
        r"seg[uú]n\s+(el|la)\s+(libro|texto|autor)", t, re.I))
    wh = bool(RE_PREGUNTA.search(t) or RE_VERBO_PREGUNTA.search(t))
    concept = bool(RE_CONCEPTUAL.search(t))
    data = bool(RE_DATOS.search(t))
    # Afirmación/verificación sobre un concepto del libro -> conceptual
    # aunque no tenga "?" ("creo que la fase 2 es Visión").
    if es_afirmacion(t) and (book_ref or concept) and not data:
        return "conceptual"
    if (book_ref and not data) or (wh and not data):
        return "conceptual"
    if data or not wh:
        return "datos"
    return "conceptual"


PRESENTACION_FIJA = """Soy el Asistente de Reingeniería de Procesos de la UNLaR (Ingeniería en Sistemas de Información).

Funciono 100% sin Internet: mi fuente principal es el libro de la cátedra "Reingeniería de Procesos para Sistemas de Información" (Escobar, Santillán Escudero y Silva, 2026, con el anexo de Gramajo). No uso datos personales ni servicios en la nube.

La decisión y la validación final de cualquier rediseño son tuyas.

Para arrancar, contame del proceso que querés analizar (etapa 1 — delimitación):
- nombre del proceso
- propósito
- destinatarios
- evento de inicio y de fin

Comandos útiles: /ficha (ver la ficha del proceso), /avanzar, /fuentes (autorizar fuentes adicionales), /informe (generar informe), /nuevo (reiniciar), /ayuda, /salir."""


AYUDA = """Comandos:
  /fuentes     autorizar fuentes adicionales (conocimiento general y archivos)
  /nofuentes   volver a usar solo el libro
  /agregar R   agregar un archivo .txt/.md como fuente adicional
  /avanzar     pasar a la siguiente etapa si la ficha está completa
  /ficha       ver la ficha del proceso
  /informe     generar el informe markdown del caso
  /debug       mostrar puntajes de recuperación
  /nuevo       reiniciar la conversación
  /ayuda  /salir
Todo lo conversado se guarda en registros/.
La decisión y validación final de cualquier rediseño es suya."""
