# -*- coding: utf-8 -*-
"""Servidor web local (127.0.0.1). Sin CDN ni recursos externos."""
import json
import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

_base = os.path.dirname(os.path.abspath(__file__))
if _base not in sys.path:
    sys.path.insert(0, _base)

from comun import CFG, ROOT
from nucleo import Asistente
from ficha import informe_markdown, guardar_informe

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
BOT = None
TIPOS = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".ico": "image/x-icon",
}


def bot():
    global BOT
    if BOT is None:
        BOT = Asistente()
    return BOT


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("[web] " + (fmt % args) + "\n")

    def _cors(self):
        self.send_header("Cache-Control", "no-store")

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def _leer(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8", "replace"))

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/estado":
            b = bot()
            self._json(200, {
                "ficha": b.ficha,
                "autorizado": b.autorizado,
                "citas": b.ultima_citas,
                "modelo": CFG["modelo_chat"],
            })
            return
        if u.path in ("/", "/index.html"):
            ruta = os.path.join(WEB, "index.html")
        else:
            rel = u.path.lstrip("/").replace("\\", "/")
            if ".." in rel:
                self.send_error(403)
                return
            ruta = os.path.join(WEB, rel)
        if not os.path.isfile(ruta):
            self.send_error(404)
            return
        ext = os.path.splitext(ruta)[1].lower()
        with open(ruta, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", TIPOS.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            b = bot()
            body = self._leer()
        except Exception as e:
            self._json(500, {"error": str(e)})
            return
        if u.path == "/api/mensaje":
            texto = (body.get("texto") or "").strip()
            if not texto:
                self._json(400, {"error": "Mensaje vacío"})
                return
            r = b.preguntar(texto)
            self._json(200, r)
            return
        if u.path == "/api/presentacion":
            self._json(200, b.presentacion())
            return
        if u.path == "/api/fuentes":
            b.autorizado = bool(body.get("autorizado"))
            self._json(200, {"autorizado": b.autorizado, "ficha": b.ficha})
            return
        if u.path == "/api/agregar":
            try:
                n = b.agregar_archivo(
                    ruta=body.get("nombre") or "pegado.txt",
                    nombre=body.get("nombre") or "pegado.txt",
                    texto=body.get("texto") or "",
                )
                self._json(200, {"ok": True, "fragmentos": n, "autorizado": True})
            except Exception as e:
                self._json(400, {"error": str(e)})
            return
        if u.path == "/api/informe":
            md = informe_markdown(b.ficha)
            ruta = guardar_informe(b.ficha, ROOT)
            self._json(200, {"markdown": md, "ruta": os.path.relpath(ruta, ROOT)})
            return
        if u.path == "/api/nuevo":
            b.reset()
            self._json(200, {"ok": True, "ficha": b.ficha})
            return
        self._json(404, {"error": "ruta desconocida"})


def main():
    host = CFG.get("web_host", "127.0.0.1")
    puerto = int(CFG.get("web_puerto", 8765))
    try:
        bot()
    except Exception as e:
        print(e)
        sys.exit(1)
    httpd = ThreadingHTTPServer((host, puerto), Handler)
    url = "http://%s:%s/" % (host, puerto)
    print("Interfaz web local: %s" % url)
    print("Solo escucha en esta computadora. Ctrl+C para salir.")
    webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando servidor.")


if __name__ == "__main__":
    main()
