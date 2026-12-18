/* Osservatorio Bitcoin - frontend statico, nessuna dipendenza. */
(function () {
  "use strict";

  var DATA = window.OBS_DATA || { items: [], categories: [], genres: [], sources: [], stories: [], network: {} };
  var LS = {
    get: function (k, d) { try { var v = localStorage.getItem("obtc." + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem("obtc." + k, JSON.stringify(v)); } catch (e) {} }
  };
  var settings = Object.assign({ dark: false, newtab: true, resume: true, markNew: true, orig: true }, LS.get("settings", {}));
  var favs = new Set(LS.get("favs", []));
  var myFilters = LS.get("myfilters", []);
  var prevVisit = LS.get("lastVisit", 0);
  var PAGE = 120;
  var shown = PAGE;
  var srcSort = "n";

  var PRESETS = [
    { id: "selezione", label: "La selezione", f: { p: 7 } },
    { id: "settimana", label: "Da non perdere della settimana", f: { p: 7, hot: true } },
    { id: "dev", label: "Sviluppo, sicurezza e governance", f: { p: 7, c: ["protocollo", "governance", "sicurezza"] } },
    { id: "nerd", label: "Per nerd", f: { p: 30, c: ["protocollo", "governance", "lightning", "sicurezza", "mining"] } },
    { id: "mercati", label: "Mercati e regole", f: { p: 7, c: ["etf", "policy", "mercato", "macro", "adozione"] } },
    { id: "tutto", label: "Tutto", f: { p: 30, disc: true } }
  ];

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
    return { p: 7, c: null, g: null, s: null, q: "", hot: false, fav: false, disc: false, v: "selezione" };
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
    if (p.has("p")) f.p = +p.get("p") || 7;
    ["c", "s"].forEach(function (k) { if (p.has(k)) f[k] = new Set(p.get(k).split(",").filter(Boolean)); });
    f.q = p.get("q") || "";
    ["hot", "fav", "disc"].forEach(function (k) { f[k] = p.get(k) === "1"; });
    f.v = p.get("v") || "custom";
    return f;
  }
  function custom() { F.v = "custom"; }

  function haystack(it) {
    if (it._q === null) {
      var s = srcById[it.s], c = catById[it.c];
      it._q = [it.t, it.to, it.sum, s && s.name, c && c.label].join(" ").toLowerCase();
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
  function hue(str) { var x = 0; for (var i = 0; i < str.length; i++) x = (x * 31 + str.charCodeAt(i)) % 360; return x; }
  function nf(n, d) { return Number(n).toLocaleString("it-IT", { maximumFractionDigits: d || 0, minimumFractionDigits: d || 0 }); }

  // ---------------------------------------------------------------- render: card
  function linkAttrs(u) {
    return settings.newtab ? { href: safeUrl(u), target: "_blank", rel: "noopener noreferrer" } : { href: safeUrl(u), rel: "noreferrer" };
  }
  function sourceBadge(s) {
    var b = h("span", { class: "badge", text: s ? s.badge : "?" });
    b.style.background = "hsl(" + hue(s ? s.id : "x") + " 45% 42%)";
    return b;
  }
  function card(it, opts) {
    opts = opts || {};
    var s = srcById[it.s], c = catById[it.c] || { label: it.c, id: "altro" }, g = genreById[it.g];
    var isNew = settings.markNew && prevVisit && it.d > prevVisit;
    var dot = h("span", { class: "dot" }); dot.style.background = "var(--c-" + c.id + ", var(--c-altro))";
    var story = it.st && storyById[it.st];
    var favBtn = h("button", { type: "button", class: "fav", "aria-pressed": favs.has(it.id) ? "true" : "false", "aria-label": "Preferito", title: "Preferito", text: favs.has(it.id) ? "♥" : "♡" });
    favBtn.addEventListener("click", function () {
      if (favs.has(it.id)) favs.delete(it.id); else favs.add(it.id);
      LS.set("favs", Array.from(favs));
      favBtn.setAttribute("aria-pressed", favs.has(it.id) ? "true" : "false");
      favBtn.textContent = favs.has(it.id) ? "♥" : "♡";
      if (F.fav) render();
    });
    var el = h("article", { class: "card" + (it.hot ? " hot" : "") + (it.sc ? " disc" : ""), id: "n-" + it.id },
      h("div", { class: "meta" },
        sourceBadge(s),
        h("span", { class: "src", text: s ? s.name : it.s }),
        h("time", { datetime: new Date(it.d * 1000).toISOString(), title: new Date(it.d * 1000).toLocaleString("it-IT"), text: opts.long ? shortDay(it.d) + ", " + hhmm(it.d) : hhmm(it.d) }),
        h("span", { class: "chip" }, dot, c.label),
        it.hot ? h("span", { class: "tag-hot", text: "Da non perdere" }) : null,
        isNew ? h("span", { class: "new-dot", text: "nuova" }) : null
      ),
      h("h3", null, h("a", linkAttrs(it.u), it.t)),
      it.to && settings.orig && it.to !== it.t ? h("p", { class: "orig", text: (it.nt ? "Non ancora tradotto" : "Titolo originale") + ": " + it.to }) : null,
      it.sum ? h("p", { class: "sum", text: it.sum }) : null,
      h("div", { class: "foot-row" },
        h("div", { class: "left" },
          story && !opts.inStory ? h("button", { type: "button", class: "story-link", onclick: function () { openStory(story.id); } },
            "La vicenda · " + story.items.length + " notizie da " + story.sources + " fonti") : null,
          it.sc ? h("span", { class: "why", text: "Scartata: " + (it.why || "") }) : null,
          h("a", Object.assign(linkAttrs(it.u), { class: "muted" }), "Fonte: " + (s ? s.site : ""))
        ),
        favBtn
      )
    );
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
    renderChecks("#f-src", "s", srcs, sc, function (s) { var b = sourceBadge(s); b.style.minWidth = "34px"; b.style.height = "16px"; b.style.fontSize = "9px"; return b; });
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
        myFilters.splice(i, 1); LS.set("myfilters", myFilters); render();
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
        return h("li", null, h("span", { class: "ago", text: ago(it.d) }), h("a", linkAttrs(it.u), it.t),
          h("span", { class: "ago", text: (srcById[it.s] || {}).name || "" }));
      }))
    ));
  }

  function render() {
    var now = Date.now() / 1000;
    renderFilters(now);
    var items = visibleItems(now).sort(function (a, b) { return b.d - a.d; });
    var all = DATA.items.filter(function (it) { return now - it.d <= F.p * 86400; });
    var sel = all.filter(function (it) { return !it.sc; });
    $("#counters").textContent = items.length + " notizie mostrate · nel periodo " + all.length + " raccolte, di cui " +
      sel.length + " selezionate e " + sel.filter(function (it) { return it.hot; }).length + " da non perdere";

    // barra dei giorni
    var days = [], byDay = {};
    items.forEach(function (it) { var k = dayKey(it.d); if (!byDay[k]) { byDay[k] = []; days.push(k); } byDay[k].push(it); });
    var bar = $("#daybar"); bar.textContent = "";
    days.forEach(function (k) {
      var first = byDay[k][0];
      bar.appendChild(h("button", { type: "button", onclick: function () { ensureShown(first.id); var e = document.getElementById("d-" + k); if (e) e.scrollIntoView(); } },
        dayLabel(first.d), h("b", { text: String(byDay[k].length) })));
    });

    var feed = $("#feed"); feed.textContent = "";
    if (!items.length) {
      feed.appendChild(h("p", { class: "empty", text: "Nessuna notizia con questi filtri." }));
    }
    var count = 0, lastDay = null;
    for (var i = 0; i < items.length && count < shown; i++, count++) {
      var it = items[i], k = dayKey(it.d);
      if (k !== lastDay) { feed.appendChild(h("h2", { class: "day-h", id: "d-" + k, text: dayLabel(it.d) })); lastDay = k; }
      feed.appendChild(card(it));
    }
    $("#btn-more").hidden = items.length <= shown;
    renderBreaking();
    var hash = serialize(F);
    history.replaceState(null, "", hash ? "#" + hash : location.pathname + location.search);
    if (settings.resume) LS.set("lastFilters", hash);
  }

  function ensureShown(id) {
    var items = visibleItems(Date.now() / 1000).sort(function (a, b) { return b.d - a.d; });
    var idx = items.findIndex(function (x) { return x.id === id; });
    if (idx >= shown) { shown = idx + PAGE; render(); }
  }

  // ---------------------------------------------------------------- vicenda
  function openStory(id) {
    var st = storyById[id]; if (!st) return;
    $("#story-title").textContent = st.label;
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

  // ---------------------------------------------------------------- rete
  function setNet(n) {
    if (!n) return;
    if (n.usd) $("#net-price").textContent = "$" + nf(n.usd);
    if (n.eur) $("#net-price-eur").textContent = "€" + nf(n.eur);
    if (n.height) {
      $("#net-height").textContent = nf(n.height);
      var next = Math.ceil((n.height + 1) / 210000) * 210000, left = next - n.height;
      var eta = new Date(Date.now() + left * 600000);
      $("#net-halving").textContent = "halving tra " + nf(left) + " blocchi (~" + MESI[eta.getMonth()] + " " + eta.getFullYear() + ")";
    }
    if (n.fee) $("#net-fee").textContent = [n.fee.fast, n.fee.hour, n.fee.eco].map(function (x) { return x == null ? "–" : nf(x, x < 10 && x % 1 ? 1 : 0); }).join(" · ");
    if (n.hashrate) $("#net-hash").textContent = nf(n.hashrate / 1e18, 0) + " EH/s";
    if (n.diff && n.diff.change != null) {
      var ch = n.diff.change, el = $("#net-diff");
      el.textContent = (ch > 0 ? "+" : "") + nf(ch, 2) + "%";
      el.className = "net-value " + (ch >= 0 ? "up" : "down");
      $("#net-diff-sub").textContent = "prossimo aggiustamento tra " + nf(n.diff.remaining) + " blocchi";
    }
    if (n.at) $("#net-meta").textContent = "mempool.space · " + hhmm(n.at);
  }
  function loadNet() {
    var base = "https://mempool.space/api";
    function j(u) { return fetch(base + u, { cache: "no-store" }).then(function (r) { if (!r.ok) throw 0; return r.json(); }); }
    Promise.all([
      fetch(base + "/blocks/tip/height").then(function (r) { return r.text(); }),
      j("/v1/prices"), j("/v1/fees/recommended"), j("/v1/difficulty-adjustment"), j("/v1/mining/hashrate/3d")
    ]).then(function (r) {
      setNet({ height: +r[0], usd: r[1].USD, eur: r[1].EUR, fee: { fast: r[2].fastestFee, hour: r[2].hourFee, eco: r[2].economyFee },
        diff: { change: r[3].difficultyChange, remaining: r[3].remainingBlocks }, hashrate: r[4].currentHashrate, at: Date.now() / 1000 });
    }).catch(function () { /* resta lo snapshot */ });
  }

  // ---------------------------------------------------------------- aggiornamento live
  function poll() {
    if (!/^https?:$/.test(location.protocol)) return;
    fetch("data.js?t=" + Date.now(), { cache: "no-store" }).then(function (r) { return r.text(); }).then(function (txt) {
      var i = txt.indexOf("=");
      var nd = JSON.parse(txt.slice(i + 1).trim().replace(/;\s*$/, ""));
      if (nd.generatedAt === DATA.generatedAt) return;
      var old = new Set(DATA.items.map(function (x) { return x.id; }));
      var added = nd.items.filter(function (x) { return !old.has(x.id) && !x.sc; }).length;
      DATA = nd; index(); render(); genInfo();
      if (added) {
        var nb = $("#newbar"); nb.hidden = false; nb.textContent = "";
        nb.appendChild(h("span", { text: added + (added === 1 ? " nuova notizia" : " nuove notizie") + " aggiunta ora." }));
        nb.appendChild(h("button", { type: "button", text: "Ok", onclick: function () { nb.hidden = true; } }));
      }
    }).catch(function () {});
  }
  function genInfo() {
    var d = new Date(DATA.generatedAt || Date.now());
    var ok = DATA.sources.filter(function (s) { return s.ok; }).length;
    $("#gen-info").textContent = "Ultimo aggiornamento: " + d.toLocaleString("it-IT") + " · fonti raggiungibili " + ok + "/" + DATA.sources.length +
      (DATA.translation && DATA.translation !== "attiva" ? " · traduzione " + DATA.translation : "");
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
    $("#btn-save-filter").addEventListener("click", function () {
      var inp = $("#mf-name");
      if (inp.hidden) { inp.hidden = false; inp.focus(); return; }
      var name = inp.value.trim();
      if (!name) { inp.focus(); return; }
      myFilters.push({ name: name.slice(0, 40), f: serialize(F) }); LS.set("myfilters", myFilters);
      inp.value = ""; inp.hidden = true; render();
    });
    $("#mf-name").addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); $("#btn-save-filter").click(); } });
    $("#btn-how").addEventListener("click", function () { $("#dlg-how").showModal(); });
    $("#btn-settings").addEventListener("click", function () { $("#dlg-settings").showModal(); });
    $("#btn-theme").addEventListener("click", function () { settings.dark = !settings.dark; saveSettings(); });
    $("#btn-open-filters").addEventListener("click", function () { $("#filters").classList.add("open"); });
    $("#btn-collapse-filters").addEventListener("click", function () { setCollapsed(true); $("#btn-expand-filters").focus(); });
    $("#btn-expand-filters").addEventListener("click", function () { setCollapsed(false); $("#btn-collapse-filters").focus(); });
    $("#btn-close-filters").addEventListener("click", function () { $("#filters").classList.remove("open"); });
    [["#s-dark", "dark"], ["#s-newtab", "newtab"], ["#s-resume", "resume"], ["#s-new", "markNew"], ["#s-orig", "orig"]].forEach(function (p) {
      var el = $(p[0]); el.checked = !!settings[p[1]];
      el.addEventListener("change", function () { settings[p[1]] = el.checked; saveSettings(); render(); });
    });
    $("#btn-mark-seen").addEventListener("click", function () { prevVisit = Date.now() / 1000; LS.set("lastVisit", prevVisit); render(); });
    Array.prototype.forEach.call(document.querySelectorAll("dialog"), function (d) {
      d.addEventListener("click", function (e) { if (e.target === d) d.close(); });
    });
    window.addEventListener("hashchange", function () { F = parse(location.hash.slice(1)); $("#q").value = F.q; render(); });
    window.addEventListener("pagehide", function () { LS.set("lastVisit", Date.now() / 1000); });
  }
  function setCollapsed(on) {
    settings.filtersCollapsed = !!on;
    document.body.classList.toggle("filters-collapsed", !!on);
    $("#btn-expand-filters").hidden = !on;
    $("#btn-expand-filters").setAttribute("aria-expanded", on ? "false" : "true");
    $("#btn-collapse-filters").setAttribute("aria-expanded", on ? "false" : "true");
    LS.set("settings", settings);
  }
  function saveSettings() {
    document.documentElement.dataset.theme = settings.dark ? "dark" : "light";
    $("#s-dark").checked = settings.dark;
    LS.set("settings", settings);
  }

  // ---------------------------------------------------------------- avvio
  if (location.hash.length > 1) F = parse(location.hash.slice(1));
  else if (settings.resume && LS.get("lastFilters", "")) F = parse(LS.get("lastFilters", ""));
  else F = fromPreset("selezione");
  if (F.v && F.v !== "custom" && !location.hash && !LS.get("lastFilters", "")) F = fromPreset(F.v);
  $("#q").value = F.q;
  saveSettings();
  bind();
  setCollapsed(settings.filtersCollapsed);
  render();
  genInfo();
  setNet(DATA.network);
  loadNet();
  setInterval(loadNet, 60000);
  setInterval(poll, 60000);
  // la visita corrente diventa "ultima visita" dopo 10 secondi
  setTimeout(function () { LS.set("lastVisit", Date.now() / 1000); }, 10000);
})();
