/* SPDX-License-Identifier: AGPL-3.0-or-later
   Copyright (C) 2026 Olaf Sosath */
/* SMART-VVT – automatisches Speichern mit "rückgängig", Listen, Ordnerbrowser, Darstellung */
(function () {
  "use strict";
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";

  async function api(url, method = "POST", body) {
    const r = await fetch(url, {
      method, credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf, "Accept": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = {};
    try { data = await r.json(); } catch (e) { data = { ok: false, error: "Unerwartete Antwort vom Server (" + r.status + ")." }; }
    if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); }
    if (!r.ok && data.ok !== false) data = { ok: false, error: "Fehler " + r.status };
    return data;
  }
  window.smartApi = api;

  // ---------------------------------------------------------------- Darstellung hell/dunkel
  const root = document.documentElement;
  function applyTheme(t) { if (t) root.setAttribute("data-theme", t); else root.removeAttribute("data-theme"); }
  try { applyTheme(localStorage.getItem("smartvvt-theme")); } catch (e) {}
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-theme-toggle]");
    if (!b) return;
    const isDark = root.getAttribute("data-theme") === "dark" ||
      (!root.getAttribute("data-theme") && matchMedia("(prefers-color-scheme: dark)").matches);
    const next = isDark ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem("smartvvt-theme", next); } catch (e) {}
  });

  // ---------------------------------------------------------------- Werte lesen/setzen
  function getValue(el) {
    const kind = el.dataset.kind || "text";
    if (kind === "multi") {
      return Array.from(el.querySelectorAll("input[type=checkbox]:checked:not(:disabled)")).map((c) => c.value);
    }
    if (kind === "checkbox") return el.checked;
    return el.value;
  }
  function setValue(el, v) {
    const kind = el.dataset.kind || "text";
    if (kind === "multi") {
      const set = new Set((v || []).map(String));
      el.querySelectorAll("input[type=checkbox]:not(:disabled)").forEach((c) => { c.checked = set.has(c.value); });
    } else if (kind === "checkbox") {
      el.checked = !!v;
    } else {
      el.value = v === null || v === undefined ? "" : v;
    }
    el.dispatchEvent(new CustomEvent("smart:set"));
  }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

  function statusEl(el) {
    const host = el.closest(".field, .rowline, td, .docrow, .check-host") || el.parentElement;
    let st = host.querySelector(":scope > .st");
    if (!st) { st = document.createElement("div"); st.className = "st"; host.appendChild(st); }
    return st;
  }

  function payloadFor(el, value) {
    if (el.dataset.key) return { key: el.dataset.key, value };
    return { field: el.dataset.field, value };
  }

  async function save(el, opts = {}) {
    const value = getValue(el);
    if (!opts.force && same(value, el._last)) return;
    const prev = el._last;
    el.classList.add("saving");
    const st = statusEl(el);
    st.className = "st"; st.textContent = "speichert …";
    const data = await api(el.dataset.url, "POST", payloadFor(el, value));
    el.classList.remove("saving");
    if (!data.ok) {
      st.className = "st err"; st.textContent = data.error || "Fehler beim Speichern.";
      setValue(el, prev); el._last = prev;
      return;
    }
    el._last = value;
    if (data.unchanged) { st.textContent = ""; return; }
    const undoValue = opts.undo ? null : (el.dataset.key ? prev : (data.old !== undefined ? normalizeOld(el, data.old) : prev));
    st.className = "st ok";
    st.textContent = opts.undo ? "✓ zurückgesetzt" : "✓ gespeichert";
    if (!opts.undo && !el.dataset.noUndo && !(el.dataset.key && el.type === "password")) {
      const a = document.createElement("a");
      a.href = "#"; a.className = "undo"; a.textContent = "rückgängig";
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        setValue(el, undoValue);
        save(el, { undo: true, force: true });
      });
      st.appendChild(a);
    }
    if (el.dataset.key && el.type === "password") { el.value = ""; el._last = ""; el.placeholder = value ? "•••••• (gespeichert)" : ""; }
    afterSave(el, data);
  }

  function normalizeOld(el, old) {
    const kind = el.dataset.kind || "text";
    if (kind === "multi") return (old || []).map(String);
    if (kind === "checkbox") return !!old;
    if (old === null || old === undefined) return "";
    return String(old);
  }

  function updateDocState(id, s) {
    const row = document.querySelector(`[data-doc="${id}"]`);
    if (!row) return;
    const d = row.querySelector("[data-doc-date]");
    if (d) d.textContent = s.loeschdatum || "–";
    const h = row.querySelector("[data-doc-hint]");
    if (h) { h.textContent = s.hinweis || ""; h.hidden = !s.hinweis; }
    row.classList.toggle("overdue", !!s.overdue);
    row.classList.toggle("done", s.status !== "offen");
  }

  function showMeta(row, meta) {
    const box = row && row.querySelector("[data-meta-msg]");
    if (!box || !meta) return;
    box.className = "st " + (meta.status === "ok" ? "ok" : (meta.status === "readonly" || meta.status === "locked") ? "warn" : "err");
    box.textContent = meta.message || "";
    if (meta.status === "readonly" && meta.download) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "btn small"; b.style.marginLeft = ".5rem";
      b.textContent = "💾 Datei mit Löschdatum speichern …";
      b.dataset.saveOffice = meta.download; b.dataset.filename = meta.filename; b.dataset.path = meta.path;
      box.appendChild(b);
      const hint = document.createElement("div");
      hint.className = "hint";
      hint.textContent = window.showSaveFilePicker
        ? "Der Pfad wird in die Zwischenablage kopiert. Im Speichern-Dialog ins Feld „Dateiname“ einfügen (Strg+V) und die vorhandene Datei ersetzen."
        : "Dein Browser lädt die Datei herunter. Verschiebe sie anschließend an den angegebenen Ort und ersetze die vorhandene Datei.";
      box.appendChild(hint);
    }
  }

  async function saveOfficeFile(btn) {
    const url = btn.dataset.saveOffice, name = btn.dataset.filename, path = btn.dataset.path;
    try { await navigator.clipboard.writeText(path); } catch (e) {}
    if (window.showSaveFilePicker) {
      let handle;
      try {
        handle = await window.showSaveFilePicker({ suggestedName: name, id: "smartvvt-office" });
      } catch (e) { if (e.name === "AbortError") return; handle = null; }
      if (handle) {
        const resp = await fetch(url, { credentials: "same-origin" });
        if (!resp.ok) { let j = {}; try { j = await resp.json(); } catch (e) {} alert(j.error || "Download fehlgeschlagen."); return; }
        const w = await handle.createWritable();
        await resp.body.pipeTo(w);
        btn.closest("[data-meta-msg]").className = "st ok";
        btn.closest("[data-meta-msg]").textContent = "Datei gespeichert. Bitte prüfen, ob sie die ursprüngliche Datei ersetzt hat.";
        return;
      }
    }
    const a = document.createElement("a"); a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  }

  function afterSave(el, data) {
    if (data.meta) showMeta(el.closest("[data-doc]"), data.meta);
    if (data.reload && !data.meta) { location.reload(); return; }
    if (data.docs) Object.entries(data.docs).forEach(([id, s]) => updateDocState(id, s));
    if (data.doc) { const row = el.closest("[data-doc]"); if (row) updateDocState(row.dataset.doc, data.doc); }
    if (data.frist !== undefined) { const f = document.getElementById("frist-label"); if (f) f.textContent = data.frist || "–"; }
    if (data.updated) { const u = document.getElementById("updated-at"); if (u) u.textContent = data.updated; }
    if (data.email !== undefined) { const m = el.closest("[data-user-row]")?.querySelector("[data-email]"); if (m) m.textContent = data.email; }
    if (data.recalculated) { const st = statusEl(el); st.append(` (${data.recalculated} Löschdatum/-daten neu berechnet)`); }
    if (data.exists !== undefined) {
      const t = el.closest("[data-row]")?.querySelector("[data-exists]");
      if (t) { t.textContent = data.exists ? "eingebunden" : "nicht gefunden"; t.className = "tag " + (data.exists ? "ok" : "red"); }
    }
  }

  // Manche Browser stellen nach einem Neuladen Formularwerte nach ihrer Position wieder her –
  // dadurch landeten Werte in falschen Zeilen. Maßgeblich ist immer der Wert vom Server.
  function resetToServerValue(el) {
    const kind = el.dataset.kind || "text";
    const boxes = kind === "multi" ? el.querySelectorAll("input[type=checkbox]") : (kind === "checkbox" ? [el] : []);
    boxes.forEach((c) => { c.checked = c.defaultChecked; });
    if (el.tagName === "SELECT") {
      Array.from(el.options).forEach((o) => { o.selected = o.defaultSelected; });
    } else if (kind !== "multi" && kind !== "checkbox" && "defaultValue" in el) {
      el.value = el.defaultValue;
    }
  }

  function initField(el) {
    if (el._inited) return;
    el._inited = true;
    resetToServerValue(el);
    el._last = getValue(el);
    const kind = el.dataset.kind || "text";
    if (kind === "multi") {
      el.addEventListener("change", () => save(el));
    } else if (kind === "text" || kind === "textarea") {
      let t;
      el.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => save(el), 1500); });
      el.addEventListener("change", () => { clearTimeout(t); save(el); });
    } else {
      el.addEventListener("change", () => save(el));
    }
  }
  function initAll(scope = document) { scope.querySelectorAll("[data-save]").forEach(initField); }
  window.smartInit = initAll;
  document.addEventListener("DOMContentLoaded", () => initAll());

  // ---------------------------------------------------------------- Zeilen hinzufügen / löschen / Aktionen
  document.addEventListener("click", async (ev) => {
    const add = ev.target.closest("[data-add-url]");
    if (add) {
      ev.preventDefault();
      add.disabled = true;
      const data = await api(add.dataset.addUrl, "POST", {});
      if (!data.ok) { alert(data.error || "Fehler"); add.disabled = false; return; }
      const anchor = (add.dataset.anchor || "row-") + data.id;
      sessionStorage.setItem("smartvvt-focus", anchor);
      location.hash = anchor;
      location.reload();
      return;
    }
    const del = ev.target.closest("[data-delete-url]");
    if (del) {
      ev.preventDefault();
      if (del.dataset.confirm && !confirm(del.dataset.confirm)) return;
      const data = await api(del.dataset.deleteUrl, del.dataset.method || "DELETE");
      if (!data.ok) { alert(data.error || "Löschen nicht möglich."); return; }
      const row = del.closest("[data-row], [data-doc]");
      if (row) row.remove(); else location.reload();
      return;
    }
    const padd = ev.target.closest("[data-partner-add]");
    if (padd) {
      ev.preventDefault();
      const form = padd.closest("form");
      padd.disabled = true;
      const data = await api(padd.dataset.partnerAdd, "POST", { name: form.elements.name.value, category_id: form.elements.category_id.value });
      if (!data.ok) { alert(data.error || "Fehler"); padd.disabled = false; return; }
      location.href = location.pathname + "?neu=" + data.id + "#row-" + data.id;
      return;
    }
    const browse = ev.target.closest("[data-browse]");
    if (browse) {
      ev.preventDefault();
      const row = browse.closest("[data-doc]");
      const kat = row?.querySelector('select[data-field="datenkategorie_id"]');
      const abl = row?.querySelector('input[data-field="ablauf"]');
      if (kat && kat.selectedOptions[0]?.dataset.ablauf === "1" && abl && !abl.value) {
        alert("Bitte ändere die Datenkategorie oder gebe ein Ablaufdatum ein.");
        abl.focus();
        return;
      }
      openBrowser(document.getElementById(browse.dataset.browse));
      return;
    }
    const saveOffice = ev.target.closest("[data-save-office]");
    if (saveOffice) { ev.preventDefault(); saveOfficeFile(saveOffice); return; }
  });

  // Nach dem Anlegen zur neuen Zeile springen und das erste Feld fokussieren
  document.addEventListener("DOMContentLoaded", () => {
    let id = null;
    try { id = sessionStorage.getItem("smartvvt-focus"); sessionStorage.removeItem("smartvvt-focus"); } catch (e) {}
    if (!id) return;
    const el = document.getElementById(id);
    if (!el) return;
    const det = el.closest("details"); if (det) det.open = true;
    el.scrollIntoView({ block: "center" });
    const inp = el.querySelector("input[type=text], textarea, select");
    if (inp) { inp.focus(); if (inp.select) inp.select(); }
  });

  // ---------------------------------------------------------------- Löschung bestätigen
  document.addEventListener("change", async (ev) => {
    const cb = ev.target.closest("input[data-confirm-doc]");
    if (!cb) return;
    const id = cb.dataset.confirmDoc;
    const row = cb.closest("[data-doc]") || document;
    const msg = row.querySelector("[data-confirm-msg]") || statusEl(cb);
    cb.disabled = true;
    const url = cb.checked ? `/api/document/${id}/confirm` : `/api/document/${id}/unconfirm`;
    const data = await api(url, "POST", {});
    cb.disabled = false;
    if (!data.ok) { cb.checked = !cb.checked; msg.className = "st err"; msg.textContent = data.error || "Fehler"; return; }
    if (data.doc) updateDocState(id, data.doc);
    if (!cb.checked && row.dataset && row.dataset.doc && row.classList.contains("docrow")) { location.reload(); return; }
    msg.className = "st " + (data.warn ? "err" : "ok");
    msg.textContent = data.message || (cb.checked ? "Löschung bestätigt." : "Bestätigung zurückgenommen.");
    if (data.doc && data.doc.status === "offen" && cb.checked) {
      // wiederkehrende Prüfung: Haken wieder lösen, neues Datum ist gesetzt
      cb.checked = false;
      const a = document.createElement("a"); a.href = "#"; a.className = "undo"; a.textContent = "rückgängig";
      a.addEventListener("click", async (e) => {
        e.preventDefault();
        const d2 = await api(`/api/document/${id}/unconfirm`, "POST", {});
        if (d2.ok) { updateDocState(id, d2.doc); msg.className = "st ok"; msg.textContent = "Bestätigung zurückgenommen."; }
      });
      msg.appendChild(a);
    }
    const lock = row.querySelectorAll("[data-lock-when-done]");
    lock.forEach((x) => { x.disabled = data.doc && data.doc.status !== "offen"; });
  });

  // ---------------------------------------------------------------- Abhängige Anzeigen
  document.addEventListener("change", (ev) => {
    const t = ev.target;
    if (t.matches("[data-toggle-target]")) {
      const target = document.getElementById(t.dataset.toggleTarget);
      if (target) target.hidden = !t.checked;
    }
    if (t.matches("select[data-art-select]")) {
      const flag = t.selectedOptions[0]?.dataset.flag === "1";
      const b = t.closest("[data-doc]")?.querySelector("[data-browse]");
      if (b) b.hidden = !flag;
    }
  });

  // ---------------------------------------------------------------- Ordnerbrowser
  let dlg, dlgTarget, dlgPath = "";
  function openBrowser(target) {
    dlgTarget = target;
    dlg = dlg || document.getElementById("browser");
    if (!dlg) return;
    dlg.showModal();
    let start = (target.value || "").replace(/\//g, "\\");
    if (start && !start.endsWith("\\") && /\.[A-Za-z0-9]{1,5}$/.test(start)) start = start.substring(0, start.lastIndexOf("\\"));
    load(start).then((ok) => { if (!ok) load(""); });
  }
  async function load(path) {
    const body = dlg.querySelector(".dbody");
    body.innerHTML = '<div class="muted small" style="padding:.5rem">lädt …</div>';
    const data = await api("/api/browse?path=" + encodeURIComponent(path), "GET");
    if (!data.ok) { body.innerHTML = `<div class="st err" style="padding:.5rem">${escapeHtml(data.error || "Fehler")}</div>`; return false; }
    dlgPath = data.path;
    dlg.querySelector(".path").textContent = data.path || "Freigaben";
    dlg.querySelector("[data-choose-dir]").disabled = !data.path;
    const up = dlg.querySelector("[data-up]");
    up.disabled = data.parent === null || data.parent === undefined;
    up.onclick = () => load(data.parent || "");
    body.innerHTML = "";
    if (!data.entries.length) body.innerHTML = '<div class="empty" style="padding:.5rem">Keine Einträge.</div>';
    data.entries.forEach((e) => {
      const div = document.createElement("div");
      div.className = "entry";
      div.innerHTML = `<span>${e.dir ? "📁" : "📄"}</span><span>${escapeHtml(e.name)}</span>`;
      div.addEventListener("click", () => { if (e.dir) load(e.path); else choose(e.path); });
      body.appendChild(div);
    });
    return true;
  }
  function choose(path) {
    dlgTarget.value = path;
    dlgTarget.dispatchEvent(new Event("change", { bubbles: true }));
    dlg.close();
  }
  document.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-choose-dir]")) { ev.preventDefault(); choose(dlgPath); }
    if (ev.target.closest("[data-close-dialog]")) { ev.preventDefault(); ev.target.closest("dialog").close(); }
  });
  function escapeHtml(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
})();
