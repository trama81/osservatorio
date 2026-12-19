/* Osservatorio - frontend statico, nessuna dipendenza.
   Ogni argomento (Bitcoin, AI, ...) ha dati, filtri, viste salvate e preferiti indipendenti. */
(function () {
  "use strict";

  var EMPTY = { items: [], categories: [], genres: [], sources: [], stories: [], presets: [] };
  var TOPICS = (window.OBS_TOPICS && window.OBS_TOPICS.topics) || [];
  window.OBS_DATA_BY = window.OBS_DATA_BY || {};
  // data.js ha solo gli ultimi 7 giorni; data-old.js (giorni precedenti) si scarica quando serve
  window.OBS_OLD_BY = window.OBS_OLD_BY || {};
  var oldLoading = {};
  var TOPIC = null;   // argomento corrente (oggetto di TOPICS)
  var DATA = EMPTY;
  var store = function (k) { return "obtc." + k; };
  var LS = {
    get: function (k, d) { try { var v = localStorage.getItem(store(k)); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem(store(k), JSON.stringify(v)); } catch (e) {} },
    // chiavi per argomento: preferiti, viste salvate, ultimi filtri, ultima visita
    tget: function (k, d) { return LS.get(TOPIC.id + "." + k, d); },
    tset: function (k, v) { LS.set(TOPIC.id + "." + k, v); }
  };
  // migrazione: prima c'era solo Bitcoin, con chiavi senza argomento
  (function () {
    try {
      ["favs", "myfilters", "lastFilters", "lastVisit"].forEach(function (k) {
        var old = localStorage.getItem(store(k));
        if (old !== null && localStorage.getItem(store("bitcoin." + k)) === null) localStorage.setItem(store("bitcoin." + k), old);
        if (old !== null) localStorage.removeItem(store(k));
      });
    } catch (e) {}
  })();
  var readSet = new Set();
  var settings = Object.assign({ dark: false, newtab: true, resume: true, markNew: true, dimRead: true, orig: true, translate: true }, LS.get("settings", {}));
  var favs = new Set();
  var myFilters = [];
  var prevVisit = 0;
  var PAGE = 120;
  var shown = PAGE;
  var srcSort = "n";
  var PRESETS = [];

  var $ = function (s) { return document.querySelector(s); };
  function h(tag, attrs) {
    var el = document.createElement(tag);
    if (attrs) for (var k in attrs) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      if (Array.isArray(c)) c.forEach(function (x) { if (x) el.appendChild(typeof x === "string" ? document.createTextNode(x) : x); });
      else el.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    }
    return el;
  }
  function safeUrl(u) { return /^https?:\/\//i.test(u || "") ? u : "#"; }

  // ---------------------------------------------------------------- indici
  var catById = {}, genreById = {}, srcById = {}, storyById = {}, itemById = {};
  function index() {
    catById = {}; genreById = {}; srcById = {}; storyById = {}; itemById = {};
    DATA.categories.forEach(function (c) { catById[c.id] = c; });
    DATA.genres.forEach(function (g) { genreById[g.id] = g; });
    DATA.sources.forEach(function (s) { srcById[s.id] = s; });
    DATA.stories.forEach(function (s) { storyById[s.id] = s; });
    DATA.items.forEach(function (it) { itemById[it.id] = it; it._q = null; });
  }
  index();

  // ---------------------------------------------------------------- filtri
  function defaults() {
    return { p: 7, c: null, g: null, s: null, q: "", hot: false, fav: false, disc: false, v: PRESETS.length ? PRESETS[0].id : "custom" };
  }
  var F = defaults();

  function fromPreset(id) {
    var pr = PRESETS.find(function (x) { return x.id === id; });
    var f = defaults();
    if (pr) Object.keys(pr.f).forEach(function (k) { f[k] = Array.isArray(pr.f[k]) ? new Set(pr.f[k]) : pr.f[k]; });
    f.v = id;
    return f;
  }
  function serialize(f) {
    var o = {};
    if (f.p !== 7) o.p = f.p;
    ["c", "g", "s"].forEach(function (k) { if (f[k]) o[k] = Array.from(f[k]).join(","); });
    if (f.q) o.q = f.q;
    ["hot", "fav", "disc"].forEach(function (k) { if (f[k]) o[k] = 1; });
    if (f.v && f.v !== "custom") o.v = f.v;
    return new URLSearchParams(o).toString();
  }
  function parse(str) {
    var p = new URLSearchParams(str), f = defaults();
    if (p.has("p")) f.p = [1, 7, 30].indexOf(+p.get("p")) >= 0 ? +p.get("p") : 7;
    ["c", "s"].forEach(function (k) { if (p.has(k)) f[k] = new Set(p.get(k).split(",").filter(Boolean)); });
    f.q = p.get("q") || "";
    ["hot", "fav", "disc"].forEach(function (k) { f[k] = p.get(k) === "1"; });
    f.v = p.get("v") || "custom";
    return f;
  }
  function custom() { F.v = "custom"; }

  // titolo e sintesi nella lingua scelta (interruttore "Traduci in italiano")
  function itemTitle(it) { return settings.translate ? it.t : (it.to || it.t); }
  function itemSum(it) { return settings.translate ? it.sum : (it.so || it.sum); }

  function haystack(it) {
    if (it._q === null) {
      var s = srcById[it.s], c = catById[it.c];
      it._q = [it.t, it.to, it.sum, it.so, s && s.name, c && c.label].join(" ").toLowerCase();
    }
    return it._q;
  }

  function passBase(it, now, ignore) {
    if (now - it.d > F.p * 86400) return false;
    if (it.sc && !F.disc) return false;
    if (F.hot && !it.hot) return false;
    if (F.fav && !favs.has(it.id)) return false;
    if (F.c && ignore !== "c" && !F.c.has(it.c)) return false;
    if (F.g && ignore !== "g" && !F.g.has(it.g)) return false;
    if (F.s && ignore !== "s" && !F.s.has(it.s)) return false;
    if (F.q) {
      var hay = haystack(it), terms = F.q.toLowerCase().split(/\s+/).filter(Boolean);
      for (var i = 0; i < terms.length; i++) if (hay.indexOf(terms[i]) < 0) return false;
    }
    return true;
  }

  // ---------------------------------------------------------------- formattazione
  var MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"];
  var GIORNI = ["dom", "lun", "mar", "mer", "gio", "ven", "sab"];
  function dayKey(ts) { var d = new Date(ts * 1000); return d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate(); }
  function dayLabel(ts) {
    var d = new Date(ts * 1000), t = new Date();
    var today = new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime();
    var that = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    var diff = Math.round((today - that) / 86400000);
    if (diff === 0) return "Oggi";
    if (diff === 1) return "Ieri";
    return GIORNI[d.getDay()] + " " + d.getDate() + " " + MESI[d.getMonth()];
  }
  function shortDay(ts) { var d = new Date(ts * 1000); return d.getDate() + " " + MESI[d.getMonth()]; }
  function hhmm(ts) { var d = new Date(ts * 1000); return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); }
  function ago(ts) {
    var s = Date.now() / 1000 - ts;
    if (s < 3600) return Math.max(1, Math.round(s / 60)) + " min fa";
    if (s < 86400) return Math.round(s / 3600) + " h fa";
    return Math.round(s / 86400) + " g fa";
  }
  function nf(n, d) { return Number(n).toLocaleString("it-IT", { maximumFractionDigits: d || 0, minimumFractionDigits: d || 0 }); }

  // ---------------------------------------------------------------- render: card
  function linkAttrs(u) {
    return settings.newtab ? { href: safeUrl(u), target: "_blank", rel: "noopener noreferrer" } : { href: safeUrl(u), rel: "noreferrer" };
  }
  function card(it, opts) {
    opts = opts || {};
    var s = srcById[it.s], c = catById[it.c] || { label: it.c, id: "altro" }, g = genreById[it.g];
    var isNew = settings.markNew && prevVisit && it.d > prevVisit;
    var isRead = settings.dimRead && readSet.has(it.id);
    var markRead = function () { if (readSet.has(it.id)) return; readSet.add(it.id); LS.tset("read", Array.from(readSet).slice(-3000)); if (settings.dimRead) { el.classList.add("read"); } };
    var dot = h("span", { class: "dot" }); dot.style.background = "var(--c-" + c.id + ", var(--c-altro))";
    var story = it.st && storyById[it.st];
    var favBtn = h("button", { type: "button", class: "fav", "aria-pressed": favs.has(it.id) ? "true" : "false", "aria-label": "Preferito", title: "Preferito", text: favs.has(it.id) ? "★" : "☆" });
    favBtn.addEventListener("click", function () {
      if (favs.has(it.id)) favs.delete(it.id); else favs.add(it.id);
      LS.tset("favs", Array.from(favs));
      favBtn.setAttribute("aria-pressed", favs.has(it.id) ? "true" : "false");
      favBtn.textContent = favs.has(it.id) ? "★" : "☆";
      if (F.fav) render();
    });
    var el = h("article", { class: "card" + (it.hot ? " hot" : "") + (it.sc ? " disc" : "") + (isRead ? " read" : "") + (isNew ? " is-new" : ""), id: "n-" + it.id },
      h("div", { class: "meta" },
        h("time", { datetime: new Date(it.d * 1000).toISOString(), title: new Date(it.d * 1000).toLocaleString("it-IT"), text: opts.long ? shortDay(it.d) + ", " + hhmm(it.d) : hhmm(it.d) }),
        h("span", { class: "src", text: s ? s.name : it.s }),
        h("span", { class: "chip" }, dot, c.label),
        isNew ? h("span", { class: "new-dot", text: "nuova" }) : null,
        isRead ? h("span", { class: "read-tag", text: "✓ già letta" }) : null,
        favBtn
      ),
      h("h3", null, h("a", linkAttrs(it.u), itemTitle(it))),
      settings.translate && it.to && settings.orig && it.to !== it.t ? h("p", { class: "orig", text: (it.nt ? "Non ancora tradotto" : "Titolo originale") + ": " + it.to }) : null,
      itemSum(it) ? h("p", { class: "sum", text: itemSum(it) }) : null,
      (story && !opts.inStory) || it.sc ? h("div", { class: "foot-row" },
        story && !opts.inStory ? h("button", { type: "button", class: "story-link", onclick: function () { openStory(story.id); } },
          "La vicenda · " + story.items.length + " notizie da " + story.sources + " fonti") : null,
        it.sc ? h("span", { class: "why", text: "Scartata: " + (it.why || "") }) : null
      ) : null
    );
    el.querySelectorAll("a").forEach(function (a) { a.addEventListener("click", markRead); a.addEventListener("auxclick", markRead); });
    return el;
  }

  // ---------------------------------------------------------------- render: filtri
  function renderPresets() {
    var box = $("#presets"); box.textContent = "";
    PRESETS.forEach(function (p) {
      box.appendChild(h("button", { type: "button", "aria-pressed": F.v === p.id ? "true" : "false", text: p.label,
        onclick: function () { F = fromPreset(p.id); $("#q").value = ""; shown = PAGE; render(); } }));
    });
    var strip = function (x) { return x.replace(/(^|&)v=[^&]*/, ""); };
    var isSaved = F.v === "custom" && myFilters.some(function (m) { return strip(m.f) === strip(serialize(F)); });
    box.appendChild(h("button", { type: "button", "aria-pressed": F.v === "custom" && !isSaved ? "true" : "false", text: "Personalizzato", disabled: F.v !== "custom" || isSaved }));
    Array.prototype.forEach.call(document.querySelectorAll("#period button"), function (b) {
      b.setAttribute("aria-pressed", +b.dataset.p === F.p ? "true" : "false");
    });
  }

  function renderChecks(boxSel, key, list, counts, colorFn) {
    var box = $(boxSel); box.textContent = "";
    list.forEach(function (x) {
      var on = !F[key] || F[key].has(x.id);
      var cb = h("input", { type: "checkbox", checked: on });
      cb.addEventListener("change", function () {
        var all = list.map(function (y) { return y.id; });
        var set = F[key] ? new Set(F[key]) : new Set(all);
        if (cb.checked) set.add(x.id); else set.delete(x.id);
        F[key] = set.size === all.length ? null : set;
        custom(); shown = PAGE; render();
      });
      var n = counts[x.id] || 0;
      var lab = h("label", { class: n ? "" : "off" }, cb, colorFn ? colorFn(x) : null, h("span", { text: x.label || x.name }), h("span", { class: "n", text: String(n) }));
      box.appendChild(h("li", null, lab));
    });
  }

  function renderFilters(now) {
    var cc = {}, gc = {}, sc = {}, disc = 0;
    DATA.items.forEach(function (it) {
      if (passBase(it, now, "c")) cc[it.c] = (cc[it.c] || 0) + 1;
      if (passBase(it, now, "s")) sc[it.s] = (sc[it.s] || 0) + 1;
      if (it.sc && now - it.d <= F.p * 86400) disc++;
    });
    renderChecks("#f-cat", "c", DATA.categories, cc, function (c) { var d = h("span", { class: "dot" }); d.style.background = "var(--c-" + c.id + ", var(--c-altro))"; return d; });
    var srcs = DATA.sources.slice().sort(function (a, b) {
      return srcSort === "n" ? (sc[b.id] || 0) - (sc[a.id] || 0) || a.name.localeCompare(b.name) : a.name.localeCompare(b.name);
    });
    renderChecks("#f-src", "s", srcs, sc);
    $("#src-sort").textContent = srcSort === "n" ? "per numero" : "A-Z";
    $("#t-hot").checked = F.hot; $("#t-fav").checked = F.fav; $("#t-disc").checked = F.disc;
    $("#n-disc").textContent = "(" + disc + ")";
    renderPresets();
    renderMyFilters();
  }

  function renderMyFilters() {
    // le viste salvate stanno nel riquadro "Vista", prima di "Personalizzato"
    var box = $("#presets"), anchor = box.lastElementChild;
    var strip = function (x) { return x.replace(/(^|&)v=[^&]*/, ""); };
    var cur = strip(serialize(Object.assign({}, F, { v: "custom" })));
    myFilters.forEach(function (m, i) {
      var active = F.v === "custom" && strip(m.f) === cur;
      var del = h("span", { class: "del", role: "button", tabindex: "0", "aria-label": "Elimina la vista " + m.name, title: "Elimina", text: "×" });
      var remove = function (e) {
        e.stopPropagation();
        myFilters.splice(i, 1); LS.tset("myfilters", myFilters); render();
      };
      del.addEventListener("click", remove);
      del.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); remove(e); } });
      box.insertBefore(h("button", { type: "button", class: "saved", "aria-pressed": active ? "true" : "false",
        onclick: function () { F = parse(m.f); F.v = "custom"; $("#q").value = F.q; shown = PAGE; render(); } }, m.name, del), anchor);
    });
  }

  // ---------------------------------------------------------------- render: feed
  function visibleItems(now) {
    var pass = DATA.items.filter(function (it) { return passBase(it, now); });
    var passIds = new Set(pass.map(function (it) { return it.id; }));
    // nelle vicende mostra solo la principale (se passa i filtri)
    return pass.filter(function (it) {
      if (!it.st || it.sp || F.q) return true;
      var st = storyById[it.st];
      return !(st && passIds.has(st.main));
    });
  }

  function renderBreaking() {
    var br = DATA.items.filter(function (it) { return it.br; });
    var box = $("#breaking");
    box.textContent = "";
    if (!br.length) { box.hidden = true; return; }
    box.hidden = false;
    box.appendChild(h("div", { class: "breaking-box" },
      h("h2", { text: "Breaking" }),
      h("ul", null, br.map(function (it) {
        return h("li", null, h("span", { class: "ago", text: ago(it.d) }), h("a", linkAttrs(it.u), itemTitle(it)),
          h("span", { class: "ago", text: (srcById[it.s] || {}).name || "" }));
      }))
    ));
  }

  function render() {
    var now = Date.now() / 1000;
    // vista non più esistente (es. salvata prima che fosse tolta): diventa "Personalizzato"
    if (F.v && F.v !== "custom" && !PRESETS.some(function (x) { return x.id === F.v; })) F.v = "custom";
    if (needOld()) loadOld(TOPIC.id);
    renderFilters(now);
    var items = visibleItems(now).sort(function (a, b) { return b.d - a.d; });
    var feed = $("#feed"); feed.textContent = "";
    if (!items.length) {
      feed.appendChild(h("p", { class: "empty", text: "Nessuna notizia con questi filtri." }));
    }
    var nNew = settings.markNew && prevVisit ? items.filter(function (x) { return x.d > prevVisit && !x.sc; }).length : 0;
    var sb = $("#sincebar"); sb.textContent = ""; sb.hidden = !nNew;
    if (nNew) {
      sb.appendChild(h("span", null, h("b", { text: nNew + (nNew === 1 ? " novità" : " novità") }), " dalla tua ultima visita (" + dayLabel(prevVisit).toLowerCase() + " alle " + hhmm(prevVisit) + ")"));
      sb.appendChild(h("span", { class: "sb-act" },
        h("button", { type: "button", text: "Segna tutto come visto", onclick: function () { prevVisit = Date.now() / 1000; LS.tset("lastVisit", prevVisit); render(); } })));
    }
    var count = 0, lastDay = null, divDone = !nNew;
    for (var i = 0; i < items.length && count < shown; i++, count++) {
      var it = items[i], k = dayKey(it.d);
      if (!divDone && it.d <= prevVisit) { feed.appendChild(h("div", { class: "since-div", text: "Fin qui le novità · sotto, quelle che c'erano già" })); divDone = true; }
      if (k !== lastDay) { feed.appendChild(h("h2", { class: "day-h", id: "d-" + k, text: dayLabel(it.d) })); lastDay = k; }
      feed.appendChild(card(it));
    }
    $("#btn-more").hidden = items.length <= shown;
    renderBreaking();
    var hash = serialize(F);
    history.replaceState(null, "", "#" + TOPIC.id + (hash ? "&" + hash : ""));
    if (settings.resume) LS.tset("lastFilters", hash);
  }

  function ensureShown(id) {
    var items = visibleItems(Date.now() / 1000).sort(function (a, b) { return b.d - a.d; });
    var idx = items.findIndex(function (x) { return x.id === id; });
    if (idx >= shown) { shown = idx + PAGE; render(); }
  }

  // ---------------------------------------------------------------- vicenda
  function openStory(id) {
    var st = storyById[id]; if (!st) return;
    // una vicenda puo' avere notizie piu' vecchie di 7 giorni
    if (!window.OBS_OLD_BY[TOPIC.id] && st.items.some(function (x) { return !itemById[x]; })) {
      var tid = TOPIC.id;
      return loadOld(tid, function () { if (TOPIC.id === tid) openStory(id); });
    }
    $("#story-title").textContent = itemById[st.main] ? itemTitle(itemById[st.main]) : st.label;
    var body = $("#story-body"); body.textContent = "";
    var list = h("ul", { class: "story-list" });
    var ids = [st.main].concat(st.items.filter(function (x) { return x !== st.main; }));
    ids.forEach(function (iid) {
      var it = itemById[iid]; if (!it) return;
      list.appendChild(h("li", { class: iid === st.main ? "main" : "" },
        h("span", { class: "lbl", text: iid === st.main ? "Principale" : "Correlata" }),
        card(it, { inStory: true, long: true })));
    });
    body.appendChild(list);
    $("#dlg-story").showModal();
  }

  // ---------------------------------------------------------------- aggiornamento live
  function poll() {
    if (!/^https?:$/.test(location.protocol)) return;
    var tid = TOPIC.id;
    fetch(dataUrl(tid) + "?t=" + Date.now(), { cache: "no-store" }).then(function (r) { return r.text(); }).then(function (txt) {
      var last = txt.trim().split("\n").pop();
      var nd = JSON.parse(last.slice(last.indexOf("= ") + 2).replace(/;\s*$/, ""));
      window.OBS_DATA_BY[tid] = nd;
      if (tid !== TOPIC.id || nd.generatedAt === DATA.generatedAt) return;
      var old = new Set(DATA.items.map(function (x) { return x.id; }));
      var added = nd.items.filter(function (x) { return !old.has(x.id) && !x.sc; }).length;
      // i giorni precedenti, se gia' scaricati, si rinfrescano ogni 6 ore
      var od = window.OBS_OLD_BY[tid];
      if (od && Date.parse(nd.generatedAt) - Date.parse(od.generatedAt) > 6 * 3600000) loadOld(tid, null, true);
      DATA = withOld(nd, tid); PRESETS = DATA.presets || []; index(); applyCatColors(); render(); genInfo();
      if (added) {
        var nb = $("#newbar"); nb.hidden = false; nb.textContent = "";
        nb.appendChild(h("span", { text: added + (added === 1 ? " nuova notizia" : " nuove notizie") + " aggiunta ora." }));
        nb.appendChild(h("button", { type: "button", text: "Ok", onclick: function () { nb.hidden = true; } }));
      }
    }).catch(function () {});
    fetch("data/topics.js?t=" + Date.now(), { cache: "no-store" }).then(function (r) { return r.text(); }).then(function (txt) {
      var nt = JSON.parse(txt.slice(txt.indexOf("= ") + 2).trim().replace(/;\s*$/, ""));
      if (nt && nt.topics && nt.topics.length) {
        TOPICS = nt.topics;
        TOPIC = TOPICS.find(function (t) { return t.id === TOPIC.id; }) || TOPIC;
        renderTopics();
      }
    }).catch(function () {});
  }
  function genInfo() {
    var d = new Date(DATA.generatedAt || Date.now());
    var tl = $("#tagline");
    tl.innerHTML = '<svg class="tl-ico" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></svg><span class="sr">Ultimo aggiornamento: </span>';
    tl.appendChild(document.createTextNode(d.toLocaleString("it-IT")));
    tl.title = "Ultimo aggiornamento";
  }

  // ---------------------------------------------------------------- eventi
  function bind() {
    $("#q").addEventListener("input", function (e) { F.q = e.target.value.trim(); custom(); shown = PAGE; render(); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "/" && document.activeElement.tagName !== "INPUT") { e.preventDefault(); $("#q").focus(); }
    });
    Array.prototype.forEach.call(document.querySelectorAll("#period button"), function (b) {
      b.addEventListener("click", function () { F.p = +b.dataset.p; custom(); shown = PAGE; render(); });
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-all]"), function (b) {
      b.addEventListener("click", function () { F[b.dataset.all] = null; custom(); render(); });
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-none]"), function (b) {
      b.addEventListener("click", function () { F[b.dataset.none] = new Set(); custom(); render(); });
    });
    $("#src-sort").addEventListener("click", function () { srcSort = srcSort === "n" ? "az" : "n"; render(); });
    $("#t-hot").addEventListener("change", function (e) { F.hot = e.target.checked; custom(); render(); });
    $("#t-fav").addEventListener("change", function (e) { F.fav = e.target.checked; custom(); render(); });
    $("#t-disc").addEventListener("change", function (e) { F.disc = e.target.checked; custom(); render(); });
    $("#btn-more").addEventListener("click", function () { shown += PAGE; render(); });
    // Categoria e Fonte comprimibili (stato ricordato)
    Array.prototype.forEach.call(document.querySelectorAll(".fgroup.fold"), function (g) {
      var key = g.dataset.fold, btn = g.querySelector(".fold-btn");
      var set = function (closed) {
        g.classList.toggle("closed", closed);
        btn.setAttribute("aria-expanded", closed ? "false" : "true");
      };
      set(!!(settings.folded || {})[key]);
      btn.addEventListener("click", function () {
        settings.folded = Object.assign({}, settings.folded);
        settings.folded[key] = !settings.folded[key];
        set(settings.folded[key]);
        LS.set("settings", settings);
      });
    });
    // riquadro del nome: si chiude con la X, con Esc o (se vuoto) cliccando fuori
    var closeSaveView = function () { $("#mf-name").value = ""; $("#mf-row").hidden = true; };
    $("#btn-save-filter").addEventListener("click", function () {
      var inp = $("#mf-name"), row = $("#mf-row");
      if (row.hidden) { row.hidden = false; inp.focus(); return; }
      var name = inp.value.trim();
      if (!name) { inp.focus(); return; }
      myFilters.push({ name: name.slice(0, 40), f: serialize(F) }); LS.tset("myfilters", myFilters);
      closeSaveView(); render();
    });
    $("#mf-close").addEventListener("click", function () { closeSaveView(); $("#btn-save-filter").focus(); });
    $("#mf-name").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); $("#btn-save-filter").click(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeSaveView(); $("#btn-save-filter").focus(); }
    });
    document.addEventListener("pointerdown", function (e) {
      if ($("#mf-row").hidden || $("#mf-name").value.trim()) return;
      if (!$("#save-view").contains(e.target)) closeSaveView();
    });
    $("#btn-how").addEventListener("click", function () { renderHowSources(); $("#dlg-how").showModal(); });
    $("#btn-settings").addEventListener("click", function () { $("#dlg-settings").showModal(); });
    $("#btn-theme").addEventListener("click", function () { settings.dark = !settings.dark; saveSettings(); });
    $("#btn-open-filters").addEventListener("click", function () { $("#filters").classList.add("open"); });
    $("#btn-collapse-filters").addEventListener("click", function () { setCollapsed(true); $("#btn-expand-filters").focus(); });
    $("#btn-expand-filters").addEventListener("click", function () { setCollapsed(false); $("#btn-collapse-filters").focus(); });
    $("#btn-close-filters").addEventListener("click", function () { $("#filters").classList.remove("open"); });
    [["#s-dark", "dark"], ["#s-newtab", "newtab"], ["#s-resume", "resume"], ["#s-new", "markNew"], ["#s-read", "dimRead"], ["#s-orig", "orig"], ["#s-translate", "translate"]].forEach(function (p) {
      var el = $(p[0]); el.checked = !!settings[p[1]];
      el.addEventListener("change", function () { settings[p[1]] = el.checked; saveSettings(); render(); });
    });
    $("#btn-mark-seen").addEventListener("click", function () { prevVisit = Date.now() / 1000; LS.tset("lastVisit", prevVisit); render(); });
    Array.prototype.forEach.call(document.querySelectorAll("dialog"), function (d) {
      d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
    });
    window.addEventListener("hashchange", function () {
      var hh = splitHash();
      if (!hh.topic || hh.topic.id === TOPIC.id) { F = parse(hh.filters); $("#q").value = F.q; render(); }
      else switchTopic(hh.topic.id, hh.filters);
    });
    $("#v-news").addEventListener("click", function () { setView("news"); });
    $("#v-report").addEventListener("click", function () { setView("report"); });
    $("#v-trends").addEventListener("click", function () { setView("trends"); });
    $("#v-agenda").addEventListener("click", function () { setView("agenda"); });
    window.addEventListener("pagehide", function () { if (TOPIC) LS.tset("lastVisit", Date.now() / 1000); });
  }
  function setCollapsed(on) {
    settings.filtersCollapsed = !!on;
    document.body.classList.toggle("filters-collapsed", !!on);
    $("#btn-expand-filters").hidden = !on;
    $("#btn-expand-filters").setAttribute("aria-expanded", on ? "false" : "true");
    $("#btn-collapse-filters").setAttribute("aria-expanded", on ? "false" : "true");
    LS.set("settings", settings);
  }
  function renderHowSources() {
    var ul = $("#how-sources"); ul.textContent = "";
    var src = DATA.sources.slice().sort(function (a, b) { return a.name.localeCompare(b.name); });
    $("#how-nsrc").textContent = String(src.length);
    var nOk = src.filter(function (s) { return s.ok; }).length;
    $("#how-ok").textContent = "Fonti raggiungibili all'ultimo aggiornamento: " + nOk + " su " + src.length + ".";
    var ai = DATA.ai, tot = ai ? ai.gemini + ai.kw : 0;
    var how = $("#how-ai");
    how.classList.toggle("ai-warn", !!ai && ai.state !== "disattivata" && (ai.kw > 0 || ai.state !== "attiva"));
    how.textContent = !ai || ai.state === "disattivata" ? "" :
      "Ultime 24 ore: " + ai.gemini + " notizie su " + tot + " classificate da Gemini, le altre dalle parole chiave" +
      (ai.state === "attiva" ? "." : " (Gemini ora: " + ai.state + ").");
    // fonti che non rispondono da almeno 24 ore: in rosso, anche fuori dall'elenco
    var nowS = Date.now() / 1000;
    var dur = function (ts) { var hh = Math.round((nowS - ts) / 3600); return hh < 48 ? hh + " ore" : Math.round(hh / 24) + " giorni"; };
    var dead = function (s) { return !s.ok && s.down && nowS - s.down >= 86400; };
    var deadList = src.filter(dead), dw = $("#how-dead");
    dw.hidden = !deadList.length;
    dw.textContent = deadList.length ? (deadList.length === 1 ? "Non risponde da più di 24 ore: " : "Non rispondono da più di 24 ore: ") +
      deadList.map(function (s) { return s.name + " (da " + dur(s.down) + ")"; }).join(", ") + "." : "";
    src.forEach(function (s) {
      var isDead = dead(s);
      ul.appendChild(h("li", { class: s.ok ? "" : (isDead ? "dead" : "off"), title: s.ok ? "" : (isDead ? "Non risponde da più di 24 ore" : "Non raggiungibile all'ultimo aggiornamento") },
        s.name + " (" + s.site + ")" + (s.ok ? "" : isDead ? " · non risponde da " + dur(s.down) : " · non raggiungibile")));
    });
  }
  function saveSettings() {
    document.documentElement.dataset.theme = settings.dark ? "dark" : "light";
    var tb = $("#btn-theme"), lab = settings.dark ? "Passa al tema chiaro" : "Passa al tema scuro";
    tb.setAttribute("aria-label", lab); tb.title = lab;
    $("#s-dark").checked = settings.dark;
    $("#s-orig").disabled = !settings.translate;  // il titolo originale ha senso solo con la traduzione
    LS.set("settings", settings);
    if (TOPIC) applyAccent();
  }

  // ---------------------------------------------------------------- report settimanale
  window.OBS_REPORTS_BY = window.OBS_REPORTS_BY || {};
  var VIEW = ["report", "trends", "agenda"].indexOf(LS.get("view", "news")) >= 0 ? LS.get("view", "news") : "news";
  var repSel = {};   // report scelto nell'archivio, per argomento
  function loadReports(id, cb) {
    if (window.OBS_REPORTS_BY[id]) return cb(window.OBS_REPORTS_BY[id]);
    var sc = document.createElement("script");
    sc.src = "data/" + id + "/reports.js?t=" + Math.floor(Date.now() / 600000);
    sc.onload = function () { cb(window.OBS_REPORTS_BY[id] || { reports: [] }); };
    sc.onerror = function () { cb({ reports: [] }); };
    document.head.appendChild(sc);
  }
  function fmtDay(s, year) {
    var d = new Date(s + "T12:00:00");
    return d.toLocaleDateString("it-IT", year ? { day: "numeric", month: "long", year: "numeric" } : { day: "numeric", month: "long" });
  }
  // testo del modello -> nodi: "[3]" diventa un rimando alla fonte 3, il resto resta testo
  function withRefs(text, n) {
    var out = [], re = /\[(\d+)\]/g, last = 0, m, prevRef = false;
    while ((m = re.exec(text))) {
      var gap = text.slice(last, m.index), k = +m[1];
      if (gap.trim()) prevRef = false;
      if (gap) out.push(gap);
      if (k < 1 || k > n) { last = re.lastIndex; continue; }
      out.push(h("sup", prevRef ? { class: "rep-more" } : null, h("a", { href: "#", "data-ref": k, title: "Fonte " + k, text: String(k) })));
      prevRef = true;
      last = re.lastIndex;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }
  // in stampa l'elenco delle fonti va mostrato anche se compresso
  window.addEventListener("beforeprint", function () {
    document.querySelectorAll(".rep-srcbox").forEach(function (d) { d.open = true; });
  });
  function renderReport() {
    var box = $("#report"), tid = TOPIC.id;
    box.textContent = "";
    loadReports(tid, function (d) {
      if (TOPIC.id !== tid || VIEW !== "report") return;
      box.textContent = "";
      var reps = (d.reports || []).filter(function (r) { return r && r.title; });
      if (!reps.length) {
        box.appendChild(h("p", { class: "rep-empty", text: "Il primo report settimanale di " + TOPIC.name + " arriverà lunedì mattina." }));
        return;
      }
      var r = reps.find(function (x) { return x.end === repSel[tid]; }) || reps[0];
      var labels = {};
      DATA.categories.forEach(function (c) { labels[c.id] = c.label; });
      var ns = (r.sources || []).length;
      var art = h("article", { class: "rep-art" },
        h("p", { class: "rep-kicker", text: "Report settimanale · " + TOPIC.name }),
        h("h2", { text: r.title }),
        h("p", { class: "rep-meta", text: "Settimana " + (/^(8|11) /.test(fmtDay(r.start)) ? "dall'" : "dal ") + fmtDay(r.start) + " al " + fmtDay(r.end, true) + (r.n ? " · basato su " + r.n + " notizie" : "") }),
        (function () {
          var base = "data/" + tid + "/reports/osservatorio-" + tid + "-" + r.end;
          return h("p", { class: "rep-dl" }, h("span", { text: "Scarica:" }),
            h("a", { class: "btn small", href: base + ".pdf", download: "osservatorio-" + tid + "-" + r.end + ".pdf", text: "PDF" }),
            h("a", { class: "btn small", href: base + ".md", download: "osservatorio-" + tid + "-" + r.end + ".md", text: "Markdown" }));
        })(),
        h("div", { class: "rep-brief" }, h("h3", { text: "In breve" }),
          h("ul", null, (r.brief || []).map(function (b) { return h("li", null, withRefs(b, ns)); }))),
        (r.sections || []).map(function (s) {
          var cat = h("span", { class: "rep-cat", text: labels[s.cat] || s.cat });
          cat.style.setProperty("--c", "var(--c-" + s.cat + ", var(--c-altro))");
          return h("section", null, h("h3", null, cat, s.h), h("p", null, withRefs(s.p, ns)));
        }),
        (r.watch || []).length ? h("div", { class: "rep-watch" }, h("h3", { text: "Da seguire la prossima settimana" }),
          h("ul", null, r.watch.map(function (w) { return h("li", null, withRefs(w, ns)); }))) : null,
        ns ? h("details", { class: "rep-srcbox" }, h("summary", null, h("h3", { text: "Fonti (" + ns + ")" })),
          h("ol", { class: "rep-src" }, r.sources.map(function (s, i) {
            return h("li", { id: "rep-s" + (i + 1) }, (s.s ? s.s + ": " : ""), h("a", linkAttrs(s.u), s.t));
          }))) : null,
        h("p", { class: "rep-foot", text: "Sintesi scritta automaticamente da un modello AI (" + (r.model || "Gemini") + ") il " +
          new Date(r.generatedAt).toLocaleString("it-IT", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) +
          ", a partire da titoli e sintesi delle notizie raccolte. Può contenere imprecisioni: verifica sempre sulla fonte originale." })
      );
      art.addEventListener("click", function (e) {
        var a = e.target.closest("a[data-ref]");
        if (!a) return;
        e.preventDefault();
        var li = document.getElementById("rep-s" + a.dataset.ref);
        if (li) { li.closest("details").open = true; li.scrollIntoView({ block: "center" }); li.querySelector("a").focus(); }
      });
      var side = h("aside", { class: "rep-side" }, h("h3", { text: "Archivio" }),
        h("ul", null, reps.map(function (x) {
          return h("li", null, h("button", { type: "button", "aria-current": x === r ? "true" : "false",
            text: fmtDay(x.start) + " – " + fmtDay(x.end, true),
            onclick: function () { repSel[tid] = x.end; renderReport(); window.scrollTo({ top: $("#report").offsetTop - 10 }); } }));
        })));
      box.appendChild(art);
      box.appendChild(side);
    });
  }
  function setView(v) {
    VIEW = ["report", "trends", "agenda"].indexOf(v) >= 0 ? v : "news";
    LS.set("view", VIEW);
    $("#v-news").setAttribute("aria-selected", VIEW === "news" ? "true" : "false");
    $("#v-report").setAttribute("aria-selected", VIEW === "report" ? "true" : "false");
    $("#v-trends").setAttribute("aria-selected", VIEW === "trends" ? "true" : "false");
    $("#layout").hidden = VIEW !== "news";
    $("#report").hidden = VIEW !== "report";
    $("#trends").hidden = VIEW !== "trends";
    $("#v-agenda").setAttribute("aria-selected", VIEW === "agenda" ? "true" : "false");
    $("#agenda").hidden = VIEW !== "agenda";
    if (VIEW === "agenda" && TOPIC) renderAgenda();
    if (VIEW === "report" && TOPIC) renderReport();
    if (VIEW === "trends" && TOPIC) renderTrends();
  }

  // ---------------------------------------------------------------- tendenze (calcolate nel browser, nessun costo)
  var STOP = new Set(("the a an and or of to in on at for with from by as is are was were be been it its this that these those " +
    "into over after before about than more most new now how why what who when will can could would should may might not no but " +
    "your our their his her they we you i us up out off just via vs amid says said say week year years day days first one two " +
    "il lo la i gli le un una uno di da del della dei delle dello degli al alla ai alle nel nella nei nelle sul sulla su per con tra fra " +
    "e ed o che non come più piu dopo prima sono è ha hanno anche ma se cosa perché quando dove nuovo nuova nuovi ecco oggi " +
    "s t ll re ve d m 000 2025 2026 million billion milioni miliardi available model models proposal draft review update updates introducing announces launches report read full story").split(" "));
  function dayKey(ts) { var d = new Date(ts * 1000); return d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate(); }
  function pct(a, b) { return b ? Math.round((a - b) / b * 100) : null; }
  function tCard(title, sub, body, cls) {
    return h("section", { class: "tr-card" + (cls ? " " + cls : "") }, h("h3", { text: title }), sub ? h("p", { class: "tr-sub", text: sub }) : null, body);
  }
  function renderTrends() {
    var box = $("#trends"), tid = TOPIC.id;
    if (!window.OBS_OLD_BY[tid]) { box.textContent = ""; box.appendChild(h("p", { class: "rep-empty", text: "Calcolo delle tendenze…" })); return loadOld(tid, function () { if (TOPIC.id === tid && VIEW === "trends") renderTrends(); }); }
    box.textContent = "";
    var now = Date.now() / 1000, W = 7 * 86400;
    var items = DATA.items.filter(function (it) { return !it.sc; });
    var cur = items.filter(function (it) { return it.d > now - W; });
    var prev = items.filter(function (it) { return it.d <= now - W && it.d > now - 2 * W; });

    // 1. notizie al giorno (30 giorni)
    var days = [], byDay = {}, t0 = new Date(); t0.setHours(12, 0, 0, 0);
    for (var i = 29; i >= 0; i--) { var dd = new Date(t0.getTime() - i * 86400000); var k = dayKey(dd / 1000); days.push({ k: k, d: dd, n: 0, hot: 0 }); byDay[k] = days[days.length - 1]; }
    items.forEach(function (it) { var b = byDay[dayKey(it.d)]; if (b) { b.n++; if (it.hot) b.hot++; } });
    var max = Math.max.apply(null, days.map(function (x) { return x.n; })) || 1;
    var peaks = days.slice().sort(function (a, b) { return b.n - a.n; }).slice(0, 3).filter(function (x) { return x.n; });
    var tot30 = days.reduce(function (s, x) { return s + x.n; }, 0);
    var chart = h("div", { class: "tr-days", role: "img", "aria-label": "Notizie al giorno negli ultimi 30 giorni" },
      days.map(function (x, j) {
        var pk = peaks.indexOf(x) >= 0, lbl = x.d.toLocaleDateString("it-IT", { weekday: "short", day: "numeric", month: "short" });
        return h("div", { class: "tr-day" + (pk ? " peak" : "") + (x === peaks[0] ? " tr-top" : "") + (j === days.length - 1 ? " today" : ""), title: lbl + ": " + x.n + " notizie (" + x.hot + " da non perdere)" },
          pk ? h("span", { class: "tr-val", text: String(x.n) }) : null,
          (function () { var b = h("span", { class: "tr-bar" }); b.style.height = x.n ? "max(3px, calc((100% - 18px) * " + (x.n / max).toFixed(3) + "))" : "0"; return b; })(),
          h("span", { class: "tr-x", text: (j % 7 === 1 || j === days.length - 1) ? (j === days.length - 1 ? "oggi" : x.d.toLocaleDateString("it-IT", { day: "numeric", month: "short" })) : "" }));
      }));
    var pkTxt = peaks.length ? "Picchi: " + peaks.map(function (x) { return x.d.toLocaleDateString("it-IT", { weekday: "long", day: "numeric" }) + " (" + x.n + ")"; }).join(", ") : "";
    box.appendChild(tCard("Notizie al giorno", tot30 + " notizie negli ultimi 30 giorni, media " + Math.round(tot30 / 30) + " al giorno. " + pkTxt + ".", chart, "wide"));

    // 2. categorie in crescita o in calo
    var cc = {}, cp = {};
    cur.forEach(function (it) { cc[it.c] = (cc[it.c] || 0) + 1; });
    prev.forEach(function (it) { cp[it.c] = (cp[it.c] || 0) + 1; });
    // la settimana prima del 18 dic ha solo le notizie recuperate a ritroso dai feed: il confronto e' falsato
    var thin = prev.length < cur.length / 2;
    var cats = DATA.categories.filter(function (c) { return cc[c.id] || cp[c.id] >= 3; }).map(function (c) {
      return { c: c, n: cc[c.id] || 0, p: cp[c.id] || 0, v: pct(cc[c.id] || 0, cp[c.id] || 0) };
    }).sort(function (a, b) { return b.n - a.n; });
    var cmax = Math.max.apply(null, cats.map(function (x) { return Math.max(x.n, x.p); })) || 1;
    var clist = h("ul", { class: "tr-cats" }, cats.map(function (x) {
      var up = x.v === null ? x.n > 0 : x.v > 0, flat = x.v !== null && Math.abs(x.v) < 10;
      var bar = h("span", { class: "tr-cbar" }), ghost = h("span", { class: "tr-cghost" });
      bar.style.width = (x.n / cmax * 100) + "%"; ghost.style.width = (x.p / cmax * 100) + "%";
      bar.style.setProperty("--c", "var(--c-" + x.c.id + ", var(--c-altro))");
      return h("li", { title: x.c.label + ": " + x.n + " questa settimana, " + x.p + " la settimana prima" },
        h("span", { class: "tr-cname", text: x.c.label }),
        h("span", { class: "tr-ctrack" }, ghost, bar),
        h("span", { class: "tr-cn", text: String(x.n) }),
        h("span", { class: "tr-delta " + (flat ? "flat" : up ? "up" : "down"), text: x.v === null ? "nuova" : (flat ? "≈ " : up ? "▲ +" : "▼ ") + Math.min(x.v, 999) + "%" }));
    }));
    box.appendChild(tCard("Categorie in crescita o in calo", "Ultimi 7 giorni rispetto ai 7 precedenti (barra chiara)." +
      (thin ? " Nota: la settimana precedente ha poche notizie (" + prev.length + " contro " + cur.length + "), le percentuali sono gonfiate." : ""), clist));

    // 3. parole del momento
    var skip = new Set([TOPIC.id, (TOPIC.name || "").toLowerCase(), "btc"]);
    function words(list) {
      var m = {}, shape = {};
      list.forEach(function (it) {
        var seen = new Set();
        ((it.to || it.t) + "").replace(/[‘’`]/g, "'").split(/[^\p{L}\p{N}.\-+]+/u).forEach(function (w) {
          w = w.replace(/^[.\-]+|[.\-]+$/g, "").replace(/'s$/i, "");
          var k = w.toLowerCase();
          if (k.length < 3 && !/^[A-Z0-9]{2}$/.test(w)) return;
          if (STOP.has(k) || skip.has(k) || /^\d+$/.test(k) || seen.has(k)) return;
          seen.add(k); m[k] = (m[k] || 0) + 1;
          (shape[k] = shape[k] || {})[w] = (shape[k][w] || 0) + 1;
        });
      });
      return { m: m, shape: shape };
    }
    var wc = words(cur), wp = words(prev);
    var top = Object.keys(wc.m).filter(function (k) { return wc.m[k] >= 3; })
      .sort(function (a, b) { return (wc.m[b] - (wp.m[b] || 0) / 2) - (wc.m[a] - (wp.m[a] || 0) / 2); }).slice(0, 18);
    var wmax = top.length ? wc.m[top[0]] : 1;
    var cloud = h("div", { class: "tr-words" }, top.map(function (k) {
      var sh = wc.shape[k], disp = Object.keys(sh).sort(function (a, b) { return sh[b] - sh[a]; })[0];
      disp = disp === disp.toLowerCase() ? disp.charAt(0).toUpperCase() + disp.slice(1) : disp;
      var isNew = !thin && !wp.m[k];
      var b = h("button", { type: "button", class: "tr-word" + (isNew ? " new" : ""), title: "Cerca \"" + disp + "\" nelle notizie",
        onclick: function () { F = fromPreset("custom"); F.p = 7; F.q = disp; F.v = "custom"; $("#q").value = disp; setView("news"); render(); window.scrollTo({ top: 0 }); } },
        disp, h("span", { class: "tr-wn", text: String(wc.m[k]) }), isNew ? h("span", { class: "tr-wnew", text: "nuova" }) : null);
      b.style.fontSize = (13 + 7 * Math.sqrt(wc.m[k] / wmax)) + "px";
      return b;
    }));
    box.appendChild(tCard("Parole del momento", "I termini più ricorrenti nei titoli degli ultimi 7 giorni. Tocca una parola per cercarla.", cloud));

    // 4. vicende più seguite
    var sts = DATA.stories.filter(function (s) { return s.d > now - W; })
      .sort(function (a, b) { return b.sources - a.sources || b.items.length - a.items.length; }).slice(0, 6);
    var slist = h("ol", { class: "tr-stories" }, sts.map(function (s) {
      var main = itemById[s.main];
      return h("li", null, h("button", { type: "button", onclick: function () { openStory(s.id); } },
        h("span", { class: "tr-sn" }, h("b", { text: String(s.sources) }), " fonti"),
        h("span", { class: "tr-st" }, h("span", { text: main ? itemTitle(main) : s.label }),
          h("small", { text: s.items.length + " notizie · " + ago(s.d) + (s.hot ? " · da non perdere" : "") }))));
    }));
    box.appendChild(tCard("Vicende più seguite", "Le storie riprese da più fonti negli ultimi 7 giorni.", sts.length ? slist : h("p", { class: "tr-sub", text: "Nessuna vicenda ripresa da più fonti." })));

    // 5. fonti più attive
    var sc = {};
    cur.forEach(function (it) { var o = sc[it.s] = sc[it.s] || { n: 0, hot: 0 }; o.n++; if (it.hot) o.hot++; });
    var srcs = Object.keys(sc).sort(function (a, b) { return sc[b].n - sc[a].n || sc[b].hot - sc[a].hot; }).slice(0, 10);
    var smax = srcs.length ? sc[srcs[0]].n : 1;
    var flist = h("ul", { class: "tr-srcs" }, srcs.map(function (id) {
      var o = sc[id], s = srcById[id], all = h("span", { class: "tr-sall" }), hot = h("span", { class: "tr-shot" });
      all.style.width = (o.n / smax * 100) + "%"; hot.style.width = (o.hot / o.n * 100) + "%";
      all.appendChild(hot);
      return h("li", { title: (s ? s.name : id) + ": " + o.n + " notizie, " + o.hot + " da non perdere" },
        h("span", { class: "tr-sname", text: s ? s.name : id }), h("span", { class: "tr-strack" }, all),
        h("span", { class: "tr-cn", text: String(o.n) }), h("span", { class: "tr-shn", text: o.hot ? "★ " + o.hot : "" }));
    }));
    box.appendChild(tCard("Fonti più attive", "Notizie negli ultimi 7 giorni; in colore pieno quelle tra i \"da non perdere\" (★).", flist));
    box.appendChild(h("p", { class: "tr-foot", text: "Statistiche calcolate dal tuo browser sulle notizie raccolte (escluse quelle scartate). Nessun modello AI." }));
  }

  // ---------------------------------------------------------------- agenda (eventi letti nelle notizie da Gemini, nella stessa chiamata della classificazione)
  var AG_KIND = { rilascio: "Rilascio", aggiornamento: "Aggiornamento", lancio: "Lancio", conferenza: "Evento", scadenza: "Scadenza", legge: "Legge", udienza: "Tribunale", voto: "Decisione" };
  var agKind = "all";
  function agDate(s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, p[2] ? +p[2] : 1, 12); }
  function agIcs(e) {
    var f = function (x) { return x.getFullYear() + String(x.getMonth() + 1).padStart(2, "0") + String(x.getDate()).padStart(2, "0"); };
    var end = new Date(e.dt); end.setDate(end.getDate() + 1);
    var txt = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Osservatorio//Agenda//IT", "BEGIN:VEVENT",
      "UID:" + f(e.dt) + "-" + e.t.replace(/\W+/g, "").slice(0, 30) + "@osservatorio", "DTSTAMP:" + new Date().toISOString().replace(/[-:]/g, "").slice(0, 15) + "Z",
      "DTSTART;VALUE=DATE:" + f(e.dt), "DTEND;VALUE=DATE:" + f(end), "SUMMARY:" + e.t, "URL:" + e.u, "END:VEVENT", "END:VCALENDAR"].join("\r\n");
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([txt], { type: "text/calendar" })); a.download = "evento.ics"; a.click();
  }
  function renderAgenda() {
    var box = $("#agenda"); box.textContent = "";
    var today = new Date(); today.setHours(0, 0, 0, 0);
    var thisMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    var all = (DATA.events || []).map(function (e) {
      var src = srcById[e.s];
      return Object.assign({ dt: agDate(e.d), mo: e.d.length === 7, src: src ? src.name : e.s, news: settings.translate ? e.n : (e.no || e.n) }, e);
    }).filter(function (e) { return e.mo ? e.dt >= thisMonth : e.dt >= today; })
      .sort(function (a, b) { return a.dt - b.dt || a.mo - b.mo; });
    var list = all.filter(function (e) { return agKind === "all" || e.k === agKind; });
    var inDays = function (e) {
      if (e.mo) return e.dt <= today ? "questo mese" : "nel corso del mese";
      var n = Math.round((e.dt - today) / 86400000); return n <= 0 ? "oggi" : n === 1 ? "domani" : n < 60 ? "tra " + n + " giorni" : "tra " + Math.round(n / 30.4) + " mesi";
    };
    var fmtWhen = function (e) { return e.mo ? "Nel corso di " + e.dt.toLocaleDateString("it-IT", { month: "long", year: "numeric" }) : e.dt.toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long", year: "numeric" }); };
    var main = h("div", { class: "ag-main" });
    var kinds = ["all"].concat(Object.keys(AG_KIND).filter(function (k) { return all.some(function (e) { return e.k === k; }); }));
    main.appendChild(h("div", { class: "ag-chips", role: "group", "aria-label": "Tipo di evento" }, kinds.map(function (k) {
      var n = k === "all" ? all.length : all.filter(function (e) { return e.k === k; }).length;
      return h("button", { type: "button", class: "ag-chip", "aria-pressed": agKind === k ? "true" : "false", onclick: function () { agKind = k; renderAgenda(); } },
        k === "all" ? "Tutti" : AG_KIND[k], h("span", { text: String(n) }));
    })));
    var next = list.filter(function (e) { return !e.mo; })[0];
    if (next) main.appendChild(h("section", { class: "ag-next" },
      h("p", { class: "ag-kicker", text: "Prossimo evento · " + inDays(next) }),
      h("h3", { text: next.t }),
      h("p", { class: "ag-when", text: fmtWhen(next) }),
      h("p", { class: "ag-note" }, "Dalla notizia: ", h("a", { href: next.u, target: "_blank", rel: "noopener", text: next.news }), " · " + next.src)));
    var month = "", ol = h("ol", { class: "ag-list" });
    list.filter(function (e) { return e !== next; }).forEach(function (e) {
      var m = e.dt.toLocaleDateString("it-IT", { month: "long", year: "numeric" });
      if (m !== month) { month = m; ol.appendChild(h("li", { class: "ag-month", text: m.charAt(0).toUpperCase() + m.slice(1) })); }
      ol.appendChild(h("li", { class: "ag-ev k-" + e.k + (e.mo ? " ag-mo" : "") },
        h("div", { class: "ag-date", "aria-hidden": "true" }, h("b", { text: e.mo ? e.dt.toLocaleDateString("it-IT", { month: "short" }) : String(e.dt.getDate()) }),
          h("span", { text: e.mo ? "mese" : e.dt.toLocaleDateString("it-IT", { weekday: "short" }) })),
        h("div", { class: "ag-body" },
          h("p", { class: "ag-meta" }, h("span", { class: "ag-kind", text: AG_KIND[e.k] || e.k })),
          h("p", { class: "ag-title", text: e.t }),
          h("p", { class: "ag-src" }, "Dalla notizia: ", h("a", { href: e.u, target: "_blank", rel: "noopener", text: e.news }), " · " + e.src)),
        h("div", { class: "ag-side" }, h("span", { class: "ag-in", text: inDays(e) }),
          e.mo ? null : h("button", { type: "button", class: "ag-ics", title: "Aggiungi al calendario (.ics)", "aria-label": "Aggiungi " + e.t + " al calendario", onclick: function () { agIcs(e); } }, "+ Calendario"))));
    });
    main.appendChild(ol);
    if (!list.length) main.appendChild(h("p", { class: "rep-empty", text: "Nessun evento in arrivo citato nelle notizie. Gli eventi compaiono man mano che arrivano notizie che li annunciano." }));
    box.appendChild(main);
  }

  // ---------------------------------------------------------------- argomenti
  function dataUrl(id) { return "data/" + id + "/data.js"; }
  // notizie recenti + giorni precedenti (senza doppioni: i due file si sovrappongono di un giorno)
  function withOld(d, id) {
    var od = window.OBS_OLD_BY[id];
    if (!od || !od.items.length) return d;
    var have = new Set(d.items.map(function (x) { return x.id; }));
    return Object.assign({}, d, { items: d.items.concat(od.items.filter(function (x) { return !have.has(x.id); })) });
  }
  function needOld() { return F.p > 7 || F.fav; }
  function loadOld(id, cb, refresh) {
    if (window.OBS_OLD_BY[id] && !refresh) { if (cb) cb(); return; }
    if (oldLoading[id]) return;
    oldLoading[id] = true;
    var sc = document.createElement("script");
    sc.src = "data/" + id + "/data-old.js?t=" + Math.floor(Date.now() / (refresh ? 60000 : 3600000));
    sc.onload = sc.onerror = function () {
      oldLoading[id] = false;
      if (!window.OBS_OLD_BY[id]) window.OBS_OLD_BY[id] = { generatedAt: new Date().toISOString(), items: [] };
      if (TOPIC.id === id && window.OBS_DATA_BY[id]) {
        DATA = withOld(window.OBS_DATA_BY[id], id); index(); applyCatColors(); render();
      }
      if (cb) cb();
    };
    document.head.appendChild(sc);
  }
  function topicById(id) { return TOPICS.find(function (t) { return t.id === id; }); }
  function splitHash() {
    // "#ai&p=3&c=modelli" -> argomento "ai" + filtri; "#p=3" (vecchi link) -> solo filtri
    var raw = location.hash.slice(1), i = raw.indexOf("&"), head = i < 0 ? raw : raw.slice(0, i);
    var t = head.indexOf("=") < 0 ? topicById(decodeURIComponent(head)) : null;
    return { topic: t, filters: t ? (i < 0 ? "" : raw.slice(i + 1)) : raw };
  }
  function loadTopicData(id, cb) {
    if (window.OBS_DATA_BY[id]) return cb(window.OBS_DATA_BY[id]);
    var sc = document.createElement("script");
    sc.src = dataUrl(id) + "?t=" + Math.floor(Date.now() / 60000);
    sc.onload = function () { cb(window.OBS_DATA_BY[id] || EMPTY); };
    sc.onerror = function () { cb(EMPTY); };
    document.head.appendChild(sc);
  }
  function applyAccent() {
    var st = document.documentElement.style;
    if (TOPIC.accent) st.setProperty("--accent", TOPIC.accent); else st.removeProperty("--accent");
    var ink = settings.dark ? TOPIC.accent_ink_dark : TOPIC.accent_ink;
    if (ink) st.setProperty("--accent-ink", ink); else st.removeProperty("--accent-ink");
    if (TOPIC.accent) st.setProperty("--hot", TOPIC.accent); else st.removeProperty("--hot");
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta && TOPIC.accent) meta.setAttribute("content", TOPIC.accent);
  }
  var colored = [];
  function applyCatColors() {
    // colori delle categorie definiti in rules.json (per gli argomenti senza colori nel CSS)
    var st = document.documentElement.style;
    colored.forEach(function (v) { st.removeProperty(v); });
    colored = [];
    DATA.categories.forEach(function (c) {
      if (c.color) { st.setProperty("--c-" + c.id, c.color); colored.push("--c-" + c.id); }
    });
  }
  function applyTopicChrome() {
    var title = "Osservatorio " + TOPIC.name;
    document.title = title;
    $("#title").textContent = title;
    $("#brand-icon").src = TOPIC.icon || "assets/icon.svg";
    var fav = document.querySelector('link[rel="icon"]');
    if (fav && TOPIC.icon) fav.href = TOPIC.icon;
    Array.prototype.forEach.call(document.querySelectorAll("[data-topic]"), function (el) {
      var t = el.dataset.topic;
      el.hidden = !(t === TOPIC.id || (t === "*" && !document.querySelector('[data-topic="' + TOPIC.id + '"]')));
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-topic-note]"), function (el) { el.hidden = el.dataset.topicNote.split(" ").indexOf(TOPIC.id) < 0; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-topic-name]"), function (el) { el.textContent = TOPIC.name; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-topic-about]"), function (el) { el.textContent = TOPIC.about || ""; });
    applyAccent();
  }
  // ordine dei riquadri: scelto trascinandoli, salvato solo in questo browser
  function orderedTopics() {
    var ord = LS.get("topicOrder", []);
    var pos = function (t) { var i = ord.indexOf(t.id); return i < 0 ? 1000 + TOPICS.indexOf(t) : i; };
    return TOPICS.slice().sort(function (a, b) { return pos(a) - pos(b); });
  }
  function renderTopics() {
    var box = $("#topics"); box.textContent = "";
    var many = TOPICS.length > 1;
    orderedTopics().forEach(function (t) {
      var on = TOPIC && t.id === TOPIC.id;
      var sub = t.day == null ? "" : "24 ore: " + t.day + (t.day === 1 ? " notizia" : " notizie");
      var b = h("button", { type: "button", class: "topic", "data-id": t.id, "aria-pressed": on ? "true" : "false",
        title: "Osservatorio " + t.name + (many ? " (trascina per cambiare l'ordine)" : ""),
        onclick: function (e) { if (dragJustEnded) { e.preventDefault(); return; } if (!on) switchTopic(t.id); } },
        h("img", { src: t.icon || "assets/icon.svg", alt: "", width: 28, height: 28, draggable: "false" }),
        h("span", { class: "topic-txt" },
          h("span", { class: "topic-head" }, h("span", { class: "topic-name", text: t.name }), t.br ? h("span", { class: "topic-br", text: "breaking" }) : null),
          h("span", { class: "topic-sub", text: sub || "\u00a0" })));
      b.style.setProperty("--t-accent", t.accent || "var(--accent)");
      box.appendChild(b);
    });
  }
  var drag = null, dragJustEnded = false;
  function bindTopicDrag() {
    var box = $("#topics");
    function end(save) {
      if (!drag) return;
      clearTimeout(drag.timer);
      var was = drag.active;
      if (drag.el) drag.el.classList.remove("dragging");
      box.classList.remove("sorting");
      drag = null;
      if (was) {
        dragJustEnded = true; setTimeout(function () { dragJustEnded = false; }, 50);
        if (save) LS.set("topicOrder", Array.prototype.map.call(box.children, function (el) { return el.dataset.id; }));
        renderTopics();
      }
    }
    function start() {
      if (!drag) return;
      drag.active = true;
      drag.el.classList.add("dragging");
      box.classList.add("sorting");
      if (navigator.vibrate && drag.touch) try { navigator.vibrate(15); } catch (e) {}
    }
    box.addEventListener("pointerdown", function (e) {
      var el = e.target.closest(".topic");
      if (!el || TOPICS.length < 2 || (e.pointerType === "mouse" && e.button !== 0)) return;
      var touch = e.pointerType !== "mouse";
      drag = { el: el, x: e.clientX, y: e.clientY, touch: touch, active: false, id: e.pointerId };
      // col dito si tiene premuto un attimo, cosi' lo scorrimento della pagina resta normale
      if (touch) drag.timer = setTimeout(start, 350);
    });
    box.addEventListener("pointermove", function (e) {
      if (!drag || e.pointerId !== drag.id) return;
      if (!drag.active) {
        var far = Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 8;
        if (!far) return;
        if (drag.touch) { end(false); return; }   // il dito si e' mosso prima: e' uno scorrimento
        start();
      }
      e.preventDefault();
      var over = document.elementFromPoint(e.clientX, e.clientY);
      over = over && over.closest(".topic");
      if (!over || over === drag.el || over.parentNode !== box) return;
      var r = over.getBoundingClientRect();
      var cols = getComputedStyle(box).gridTemplateColumns.split(" ").length;
      var after = cols > 1 ? e.clientX > r.left + r.width / 2 : e.clientY > r.top + r.height / 2;
      box.insertBefore(drag.el, after ? over.nextSibling : over);
    });
    box.addEventListener("touchmove", function (e) { if (drag && drag.active) e.preventDefault(); }, { passive: false });
    box.addEventListener("contextmenu", function (e) { if (drag) e.preventDefault(); });
    box.addEventListener("pointerup", function () { end(true); });
    box.addEventListener("pointercancel", function () { end(false); });
    window.addEventListener("blur", function () { end(false); });
  }
  function switchTopic(id, filters) {
    var t = topicById(id) || TOPICS[0];
    if (!t) return;
    if (TOPIC) LS.tset("lastVisit", Date.now() / 1000);
    TOPIC = t;
    LS.set("topic", t.id);
    favs = new Set(LS.tget("favs", []));
    myFilters = LS.tget("myfilters", []);
    prevVisit = LS.tget("lastVisit", 0);
    readSet = new Set(LS.tget("read", []));
    applyTopicChrome();
    renderTopics();
    $("#feed").textContent = "";
    loadTopicData(t.id, function (d) {
      if (TOPIC.id !== t.id) return;
      DATA = withOld(d, t.id); PRESETS = DATA.presets || [];
      index(); applyCatColors();
      var last = LS.tget("lastFilters", "");
      if (filters) F = parse(filters);
      else if (settings.resume && last) F = parse(last);
      else F = fromPreset(PRESETS.length ? PRESETS[0].id : "custom");
      if (F.v && F.v !== "custom" && !filters && !last) F = fromPreset(F.v);
      $("#q").value = F.q;
      shown = PAGE;
      $("#newbar").hidden = true;
      render(); genInfo();
      if (VIEW === "report") renderReport();
      if (VIEW === "trends") renderTrends();
      if (VIEW === "agenda") renderAgenda();
      // la visita corrente diventa "ultima visita" dopo 10 secondi
      setTimeout(function () { if (TOPIC.id === t.id) LS.tset("lastVisit", Date.now() / 1000); }, 10000);
    });
  }

  // ---------------------------------------------------------------- avvio
  if (!TOPICS.length) TOPICS = [{ id: "bitcoin", name: "Bitcoin", icon: "assets/icon.svg" }];
  saveSettings();
  bind();
  bindTopicDrag();
  setCollapsed(settings.filtersCollapsed);
  setView(VIEW);
  var start = splitHash();
  switchTopic(start.topic ? start.topic.id : (start.filters ? "bitcoin" : LS.get("topic", orderedTopics()[0].id)), start.filters);
  setInterval(poll, 60000);
})();
