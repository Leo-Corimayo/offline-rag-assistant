(function () {
  const mensajes = document.getElementById("mensajes");
  const form = document.getElementById("form");
  const entrada = document.getElementById("entrada");
  const enviar = document.getElementById("enviar");
  const fichaEl = document.getElementById("ficha");
  const citasEl = document.getElementById("citas");
  const chk = document.getElementById("chk-fuentes");
  let sesion = [];

  function formatearTexto(texto) {
    if (!texto) return "";
    let s = texto
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    // Resaltar etiquetas clave
    s = s.replace(/\[Libro\]/g, '<span class="tag tag-libro">[Libro]</span>');
    s = s.replace(/\[Inferencia\]/g, '<span class="tag tag-inf">[Inferencia]</span>');
    s = s.replace(/\[Recomendaci[oó]n\]/g, '<span class="tag tag-rec">[Recomendación]</span>');
    s = s.replace(/\[Fuente adicional:[^\]]+\]/g, function(m) {
      return '<span class="tag tag-extra">' + m + '</span>';
    });
    s = s.replace(/\b(L[ií]mite documental[^\.\n]*)/gi, '<strong class="limite-doc">$1</strong>');
    return s;
  }

  function add(rol, texto) {
    const d = document.createElement("div");
    d.className = "msg " + rol;
    if (rol === "bot") {
      d.innerHTML = formatearTexto(texto);
    } else {
      d.textContent = texto;
    }
    mensajes.appendChild(d);
    mensajes.scrollTop = mensajes.scrollHeight;
    sesion.push({ rol: rol, texto: texto });
  }

  function pintarFicha(f) {
    if (!f) { fichaEl.textContent = "(sin datos)"; return; }
    let inds = "";
    if (Array.isArray(f.indicadores) && f.indicadores.length > 0) {
      inds = f.indicadores.map(function(i) {
        if (typeof i === "object") {
          return "  • " + (i.nombre || "") + " (" + (i.inicial || "?") + " → " + (i.meta || "?") + ")";
        }
        return "  • " + i;
      }).join("\n");
    } else {
      inds = "(aún no)";
    }
    fichaEl.textContent =
      "Etapa: " + (f.etapa || 1) + " de 7\n" +
      "Proceso: " + (f.nombre || "(falta)") + "\n" +
      "Propósito: " + (f.proposito || "(falta)") + "\n" +
      "Destinatarios: " + (f.destinatarios || "(falta)") + "\n" +
      "Inicio/Fin: " + (f.inicio || "(falta)") + " / " + (f.fin || "(falta)") + "\n" +
      "AS-IS: " + (f.actividades || "(falta)") + "\n" +
      "Responsables: " + (f.responsables || "(falta)") + "\n" +
      "Problemas: " + (f.problemas || "(falta)") + "\n" +
      "TO-BE: " + (f.tobe || "(aún no)") + "\n" +
      "SI / IA: " + (f.si_ia || "(aún no)") + "\n" +
      "Indicadores:\n" + inds + "\n" +
      "Plan: " + (f.plan || "(aún no)");
  }

  function pintarCitas(citas) {
    if (!citas || !citas.length) {
      citasEl.innerHTML = '<p class="nota">Sin citas en este turno.</p>';
      return;
    }
    citasEl.innerHTML = "";
    citas.forEach(function (c) {
      const p = document.createElement("div");
      p.className = "cita";
      p.innerHTML = "<strong></strong><span></span>";
      p.querySelector("strong").textContent = c.etiqueta || "";
      p.querySelector("span").textContent = c.extracto || "";
      citasEl.appendChild(p);
    });
  }

  async function api(path, body) {
    const r = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    return r.json();
  }

  form.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    const t = entrada.value.trim();
    if (!t) return;
    entrada.value = "";
    add("user", t);
    enviar.disabled = true;

    const wait = document.createElement("div");
    wait.className = "msg sys esperando";
    wait.textContent = "Generando respuesta con modelo local (sin Internet)...";
    mensajes.appendChild(wait);
    mensajes.scrollTop = mensajes.scrollHeight;

    try {
      const r = await api("/api/mensaje", { texto: t });
      wait.remove();
      add(r.tipo === "error" ? "sys" : "bot", r.texto || r.error || "");
      pintarFicha(r.ficha);
      pintarCitas(r.citas);
      if (r.autorizado !== undefined) chk.checked = !!r.autorizado;
    } catch (e) {
      wait.remove();
      add("sys", "No se pudo comunicar con el asistente local: " + e);
    }
    enviar.disabled = false;
    entrada.focus();
  });

  entrada.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      form.dispatchEvent(new Event("submit"));
    }
  });

  chk.addEventListener("change", async function () {
    await api("/api/fuentes", { autorizado: chk.checked });
    add("sys", chk.checked
      ? "Fuentes adicionales AUTORIZADAS (conocimiento externo no verificado; sin Internet)."
      : "Solo el libro como fuente.");
  });

  document.getElementById("btn-agregar").addEventListener("click", async function () {
    const texto = document.getElementById("extra-txt").value.trim();
    const nombre = document.getElementById("extra-nombre").value.trim() || "fuente.txt";
    if (!texto) { add("sys", "Pegá texto antes de agregar."); return; }
    const r = await api("/api/agregar", { texto: texto, nombre: nombre });
    add("sys", r.error || ("Fuente '" + nombre + "' agregada (" + r.fragmentos + " fragmentos). Fuentes autorizadas."));
    document.getElementById("extra-txt").value = "";
    chk.checked = true;
  });

  document.getElementById("btn-avanzar").addEventListener("click", async function () {
    const r = await api("/api/mensaje", { texto: "/avanzar" });
    add(r.tipo === "error" ? "sys" : "bot", r.texto || r.error || "");
    if (r.ficha) pintarFicha(r.ficha);
  });

  document.getElementById("btn-informe").addEventListener("click", async function () {
    const r = await api("/api/informe", {});
    descargar("informe_caso.md", r.markdown || "");
    add("sys", "Informe descargado (" + (r.ruta || "informe.md") + ").");
  });

  document.getElementById("btn-sesion").addEventListener("click", function () {
    const md = sesion.map(function (x) {
      return "## " + x.rol + "\n" + x.texto;
    }).join("\n\n");
    descargar("sesion.md", md);
  });

  document.getElementById("btn-nuevo").addEventListener("click", async function () {
    await api("/api/nuevo", {});
    mensajes.innerHTML = "";
    sesion = [];
    add("sys", "Sesión reiniciada. Etapa 1.");
    const r = await api("/api/presentacion", {});
    add("bot", r.texto || "");
    pintarFicha(r.ficha);
  });

  function descargar(nombre, texto) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([texto], { type: "text/markdown;charset=utf-8" }));
    a.download = nombre;
    a.click();
  }

  (async function inicio() {
    try {
      const r = await api("/api/presentacion", {});
      add("bot", r.texto || "");
      pintarFicha(r.ficha);
      pintarCitas(r.citas);
    } catch (e) {
      add("sys", "El motor local todavía no está listo. Inicie iniciar.bat primero.\n" + e);
    }
  })();
})();
