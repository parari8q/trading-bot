/* Zgłoś błąd: mały przycisk 🐞 na każdej stronie.
   Zgłoszenie trafia do Firestore (apps/poe-crafting/reports/{id}) ze statusem "nowe".
   Claude co godzinę je przegląda (scripts/reports.py, instrukcja w ZGLOSZENIA.md),
   naprawia prawdziwe błędy i odpisuje tutaj. */
(function () {
  "use strict";
  var VERSION = "2026121501";
  var FB = { project: "wyszukiwarka-mieszkan", key: "AIzaSyCWPm4HBU9b2oIuamit9ocsZz8tlOM3mSs" };
  var APP = "trading";
  var BASE = "https://firestore.googleapis.com/v1/projects/" + FB.project + "/databases/(default)/documents/apps/" + APP + "/reports";
  var LABEL = { "nowe": "Nowe", "w-trakcie": "Naprawiamy", "naprawione": "Naprawione", "nie-blad": "Odpowiedź" };

  // ostatnie błędy strony, dołączane do zgłoszenia
  var errs = [];
  function keep(msg) { msg = String(msg || "").slice(0, 300); if (!msg) return; errs.push(new Date().toISOString().slice(11, 19) + " " + msg); if (errs.length > 5) errs.shift(); }
  window.addEventListener("error", function (e) { keep(e.message + (e.filename ? " @ " + e.filename.split("/").pop() + ":" + e.lineno : "")); });
  window.addEventListener("unhandledrejection", function (e) { var r = e.reason; keep("Promise: " + (r && r.message ? r.message : r)); });
  window.appErrors = function () { return errs.slice(); };

  function where() {
    var names = { "": "Pulpit", "chart": "Wykresy", "variants": "Strategie", "variant": "Wersja strategii", "history": "Historia", "rynek": "Mapa rynku", "skaner": "Skaner", "alerty": "Alerty" };
    var parts = location.hash.replace(/^#\/?/, "").split("/");
    var t = names[parts[0]] || parts[0] || "Pulpit";
    if (parts[1]) t += " · " + decodeURIComponent(parts[1]);
    var per = document.querySelector("[data-per].on");
    if (per) t += " · " + per.textContent.trim();
    return t.slice(0, 200);
  }

  // Firestore REST: zamiana zwykłego obiektu na pola i z powrotem
  function enc(v) {
    if (Array.isArray(v)) return { arrayValue: { values: v.map(enc) } };
    if (typeof v === "number") return { integerValue: String(v) };
    return { stringValue: String(v) };
  }
  function dec(f) {
    if (!f) return null;
    if ("stringValue" in f) return f.stringValue;
    if ("integerValue" in f) return +f.integerValue;
    if ("timestampValue" in f) return f.timestampValue;
    if ("arrayValue" in f) return (f.arrayValue.values || []).map(dec);
    return null;
  }
  function rid() { var a = new Uint8Array(10); crypto.getRandomValues(a); return Array.prototype.map.call(a, function (x) { return (x % 36).toString(36); }).join(""); }

  function send(opis, gdzie) {
    var doc = { opis: opis, gdzie: gdzie, strona: location.pathname + location.search + location.hash, wersja: VERSION,
      urzadzenie: navigator.userAgent.slice(0, 300), ekran: innerWidth + "x" + innerHeight, bledy: errs.slice(),
      createdAt: new Date().toISOString(), status: "nowe" };
    var fields = {}; for (var k in doc) fields[k] = enc(doc[k]);
    return fetch(BASE + "?documentId=" + rid() + "&key=" + FB.key, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fields: fields }) })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); });
  }
  function list() {
    return fetch(BASE + "?pageSize=100&key=" + FB.key, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (j) {
      return (j.documents || []).map(function (d) { var o = { id: d.name.split("/").pop() }; for (var k in d.fields) o[k] = dec(d.fields[k]); return o; })
        .sort(function (a, b) { return String(b.createdAt).localeCompare(String(a.createdAt)); });
    });
  }

  var CSS = ".poebug{position:fixed;right:10px;bottom:calc(10px + env(safe-area-inset-bottom));z-index:2147483000;width:34px;height:34px;border-radius:50%;border:1px solid #2a333d;background:#171d24;color:#e6e9ec;font-size:16px;line-height:1;cursor:pointer;opacity:.75;box-shadow:0 2px 8px rgba(0,0,0,.4)}" +
    ".poebug:hover,.poebug:focus-visible{opacity:1;border-color:#4c9aff}" +
    ".poebugd{border:1px solid #2a333d;border-radius:12px;background:#171d24;color:#e6e9ec;padding:0;width:min(520px,calc(100vw - 20px));max-height:calc(100vh - 20px);font:15px/1.45 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}" +
    ".poebugd::backdrop{background:rgba(0,0,0,.55)}" +
    ".poebugd form{padding:14px 16px;display:flex;flex-direction:column;gap:8px}" +
    ".poebugd h2{margin:0;font:700 19px system-ui,sans-serif;color:#4c9aff}" +
    ".poebugd p{margin:0}.poebugd .m{color:#8b96a3;font-size:13px}" +
    ".poebugd label{display:flex;flex-direction:column;gap:3px;font-weight:700;font-size:14px}" +
    ".poebugd input,.poebugd textarea{font:inherit;font-weight:400;color:inherit;background:#0f1419;border:1px solid #2a333d;border-radius:8px;padding:7px 9px}" +
    ".poebugd textarea{min-height:90px;resize:vertical}" +
    ".poebugd .row{display:flex;gap:8px;justify-content:flex-end;align-items:center;flex-wrap:wrap}" +
    ".poebugd button{font:700 15px system-ui,sans-serif;border-radius:8px;padding:6px 14px;cursor:pointer;border:1px solid #4c9aff;background:none;color:#4c9aff}" +
    ".poebugd button.pri{background:#4c9aff;color:#0f1419}.poebugd button:disabled{opacity:.5;cursor:default}" +
    ".poebugd .st{margin-right:auto;font-size:14px;color:#26a69a}.poebugd .st.err{color:#ef5350}" +
    ".poebugd h3{margin:8px 0 0;font:700 15px system-ui,sans-serif;color:#8b96a3}" +
    ".poebugd ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}" +
    ".poebugd li{border:1px solid #2a333d;border-radius:8px;padding:6px 9px}" +
    ".poebugd .b{display:inline-block;font-size:12px;font-weight:700;border-radius:5px;padding:0 6px;margin-right:6px;background:#2a333d}" +
    ".poebugd .s-naprawione .b{background:#12302c;color:#26a69a}.poebugd .s-w-trakcie .b{background:#16232e;color:#8cc4ef}.poebugd .s-nie-blad .b{background:#1e262f;color:#4c9aff}" +
    ".poebugd .a{margin-top:3px;color:#c9d1d9}.poebugd .a b{color:#4c9aff}" +
    ".poebugd .o{white-space:pre-line}";

  function h(tag, attrs, kids) {
    var e = document.createElement(tag);
    for (var k in attrs || {}) { if (k === "text") e.textContent = attrs[k]; else e.setAttribute(k, attrs[k]); }
    (kids || []).forEach(function (c) { if (c) e.appendChild(c); });
    return e;
  }

  function build() {
    if (document.querySelector(".poebug")) return;
    var st = h("style"); st.textContent = CSS; document.head.appendChild(st);
    var btn = h("button", { "class": "poebug", type: "button", title: "Zgłoś błąd", "aria-label": "Zgłoś błąd", text: "🐞" });
    var d = h("dialog", { "class": "poebugd", "aria-label": "Zgłoś błąd" });
    var gd = h("input", { maxlength: "200", "aria-label": "Gdzie" });
    var op = h("textarea", { maxlength: "2000", placeholder: "Co się stało? Co klikałeś i czego się spodziewałeś?", "aria-label": "Co się stało" });
    var stt = h("span", { "class": "st", role: "status" });
    var sendB = h("button", { "class": "pri", type: "submit", text: "Wyślij" });
    var closeB = h("button", { type: "button", text: "Zamknij" });
    var ul = h("ul");
    var lh = h("h3", { text: "Zgłoszenia" }); lh.hidden = true;
    var form = h("form", { method: "dialog" }, [
      h("h2", { text: "Zgłoś błąd" }),
      h("p", { "class": "m", text: "Coś nie działa albo działa dziwnie? Opisz to. Claude sprawdza zgłoszenia co godzinę (7–22): prawdziwe błędy naprawia, a jeśli to nie błąd, odpisze tutaj. Do zgłoszenia dołączam miejsce na stronie i ostatnie błędy techniczne." })
    ]);
    var l1 = h("label", { text: "Gdzie" }); l1.appendChild(gd); form.appendChild(l1);
    var l2 = h("label", { text: "Co się stało" }); l2.appendChild(op); form.appendChild(l2);
    form.appendChild(h("div", { "class": "row" }, [stt, closeB, sendB]));
    form.appendChild(lh); form.appendChild(ul);
    d.appendChild(form);
    document.body.appendChild(btn); document.body.appendChild(d);

    function refresh() {
      list().then(function (items) {
        ul.replaceChildren(); lh.hidden = !items.length;
        items.slice(0, 20).forEach(function (r) {
          var s = LABEL[r.status] ? r.status : "nowe";
          var li = h("li", { "class": "s-" + s }, [
            h("p", { "class": "m" }, [h("span", { "class": "b", text: LABEL[s] }), document.createTextNode([String(r.createdAt || "").slice(0, 10), r.gdzie].filter(Boolean).join(" · "))]),
            h("p", { "class": "o", text: r.opis || "" })
          ]);
          if (r.odpowiedz) { var a = h("p", { "class": "a" }, [h("b", { text: "Odpowiedź: " })]); a.appendChild(document.createTextNode(r.odpowiedz)); li.appendChild(a); }
          ul.appendChild(li);
        });
      }).catch(function () { lh.hidden = false; ul.replaceChildren(h("li", { "class": "m", text: "Lista zgłoszeń jest chwilowo niedostępna." })); });
    }
    btn.addEventListener("click", function () { gd.value = where(); stt.textContent = ""; stt.className = "st"; d.showModal(); op.focus(); refresh(); });
    closeB.addEventListener("click", function () { d.close(); });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var t = op.value.trim();
      if (t.length < 3) { stt.className = "st err"; stt.textContent = "Opisz problem w kilku słowach."; op.focus(); return; }
      sendB.disabled = true; stt.className = "st"; stt.textContent = "Wysyłam…";
      send(t, gd.value.trim()).then(function () {
        op.value = ""; stt.textContent = "Dzięki! Sprawdzę to w ciągu godziny."; refresh();
      }).catch(function () {
        stt.className = "st err"; stt.textContent = "Nie udało się wysłać. Spróbuj za chwilę.";
      }).then(function () { sendB.disabled = false; });
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build); else build();
})();
