/* Bookhoard — web UI (vanilla JS, no build step) */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const PAGE = 60;
const SHELF_COLORS = ["#f0483e", "#ff9f0a", "#30b158", "#14a3a8", "#0a84ff", "#5e5ce6", "#bf5af2", "#636366"];
const SHELF_ICONS = ["📚", "⭐", "❤️", "📖", "🔖", "🐉", "🚀", "🔍", "🗡️", "🏰", "🌙", "☕", "🎓", "🧒", "🏖️", "💼", "🎨", "🧠", "🌿", "👻", "🕵️", "💌", "🏆", "📌"];

const state = {
  q: "",
  view: localStorage.getItem("bookhoard-view") || "grid",
  books: [], total: 0, offset: 0, filters: {},
  selected: new Set(), shelves: [], tags: [], stats: {}, route: "", lastListHash: "#/library", dragIds: null,
  nameOrder: localStorage.getItem("bookhoard-name-order") || localStorage.getItem("bookhoard-author-order") || "first",
};
/* ───────────────────────── language ───────────────────────── */
let LANG = (() => { try { return localStorage.getItem("bookhoard-lang") || ((navigator.language || "").toLowerCase().startsWith("pl") ? "pl" : "en"); } catch (e) { return "en"; } })();
const I18N = { pl: window.I18N_PL || {} };
function plForm(n, forms) {
  n = Math.abs(Math.trunc(n));
  if (n === 1) return forms[0];
  const d = n % 10, h = n % 100;
  return d >= 2 && d <= 4 && !(h >= 12 && h <= 14) ? forms[1] : forms[2];
}
const NUM_RE = /\d+(?:[.,]\d+)?/g;
/* exact text → translation; numbers are matched as "#" and put back */
function trLookup(text) {
  const dict = I18N[LANG];
  if (!dict) return null;
  const v = dict[text];
  if (typeof v === "string") return v;
  const nums = text.match(NUM_RE);
  if (!nums) return Array.isArray(v) ? v[2] : null;
  let w = dict[text.replace(NUM_RE, "#")];
  if (w == null) return null;
  if (Array.isArray(w)) w = plForm(parseFloat(nums[0]), w);
  let i = 0;
  return w.replace(/#/g, () => nums[i++] ?? "#");
}
/* also handles icons / arrows around a known text: "📖 Read", "Open Shelfmark ↗" */
function trText(raw) {
  const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(raw);
  const core = m[2];
  if (!core || !/[A-Za-z]/.test(core)) return null;
  let r = trLookup(core);
  if (r == null) {
    const pm = /^([^\p{L}\p{N}“"(]+)?([\s\S]*?)([\s↗›…:·]+)?$/u.exec(core);
    if (pm && (pm[1] || pm[3]) && pm[2]) { const inner = trLookup(pm[2]); if (inner != null) r = (pm[1] || "") + inner + (pm[3] || ""); }
  }
  return r == null || r === core ? null : m[1] + r + m[3];
}
function t(text, ...args) {
  let out = LANG === "en" ? text : (trLookup(text) ?? text);
  out = out.replace(/\|[a-z]+$/, "");  // "Series|page": a context marker, never shown
  args.forEach((a, i) => { out = out.split(`{${i}}`).join(String(a)); });
  return out;
}
/* translate rendered markup in place (Polish). User data (titles, authors, tags…) is left alone. */
const NO_TR = ".notranslate,.card-title,.card-author,.tag-cloud,.shelf-list,.reader-frame,.reader-title,.code,code,textarea,[contenteditable],.result .t,.result .a,.row .t,.hero h1,.hero .by,.d-desc";
const TR_ATTRS = ["title", "placeholder", "aria-label"];
function translateTree(root) {
  if (LANG === "en" || !root) return;
  if (root.nodeType === 3) { translateTextNode(root); return; }
  if (root.nodeType !== 1 || root.closest?.(NO_TR)) return;
  translateAttrs(root);
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
    acceptNode: (n) => n.nodeType === 1 ? (n.matches(NO_TR) || n.tagName === "SCRIPT" || n.tagName === "STYLE" ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP) : NodeFilter.FILTER_ACCEPT,
  });
  const texts = [];
  let n; while ((n = w.nextNode())) texts.push(n);
  texts.forEach(translateTextNode);
  root.querySelectorAll?.("[title],[placeholder],[aria-label]").forEach((el) => { if (!el.closest(NO_TR)) translateAttrs(el); });
}
function translateTextNode(n) {
  const p = n.parentElement;
  if (!p || p.closest(NO_TR)) return;
  const r = trText(n.nodeValue);
  if (r != null) n.nodeValue = r;
}
function translateAttrs(el) {
  for (const a of TR_ATTRS) {
    const v = el.getAttribute?.(a);
    if (v) { const r = trText(v); if (r != null) el.setAttribute(a, r); }
  }
}
let trObserver = null;
function startTranslator() {
  if (LANG === "en" || trObserver) return;
  translateTree(document.body);
  trObserver = new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === "characterData") translateTextNode(m.target);
      else if (m.type === "attributes") translateAttrs(m.target);
      else m.addedNodes.forEach(translateTree);
    }
  });
  trObserver.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: TR_ATTRS });
}
function setLang(l) {
  try { localStorage.setItem("bookhoard-lang", l); } catch (e) {}
  location.reload();
}
/* static markup in index.html: elements with data-i18n / data-i18n-attr */
function translateStatic() {
  $$("[data-i18n]").forEach((el) => { el.dataset.i18nSrc ??= el.textContent; el.textContent = t(el.dataset.i18nSrc); });
  $$("[data-i18n-attr]").forEach((el) => {
    for (const attr of el.dataset.i18nAttr.split(",")) {
      const key = `i18nSrc${attr.replace(/[^a-z]/gi, "")}`;
      el.dataset[key] ??= el.getAttribute(attr) || "";
      el.setAttribute(attr, t(el.dataset[key]));
    }
  });
}

/* author names: one setting for the whole app */
function an(n) { return state.nameOrder === "surname" ? surnameFirst(n) : n; }
function authorsText(list, fallback = "Unknown author") { return (list || []).map(an).join(state.nameOrder === "surname" ? "; " : ", ") || fallback; }
function setNameOrder(o) {
  state.nameOrder = o;
  try { localStorage.setItem("bookhoard-name-order", o); } catch (e) {}
  $$("#name-order button").forEach((b) => b.classList.toggle("active", b.dataset.o === o));
}

/* ───────────────────────── utilities ───────────────────────── */
async function api(path, opts = {}) {
  const o = { ...opts, headers: { "X-Bookhoard": "1", ...(opts.headers || {}) } };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers["Content-Type"] = "application/json"; delete o.json; }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch (e) { /* not json */ }
  if (r.status === 401 && data && data.setup) { location.href = "/setup"; throw new Error(data.error); }
  if (r.status === 401 && data && data.login) {  // session ended: back to the login page
    location.href = "/login?next=" + encodeURIComponent(location.pathname + location.hash);
    throw new Error(t("Please log in again"));
  }
  if (!r.ok || (data && data.error)) throw new Error((data && data.error) || `${r.status} ${r.statusText}`);
  return data;
}
function toast(msg, bad = false) {
  const t = document.createElement("div");
  t.className = "toast" + (bad ? " bad" : "");
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), bad ? 6000 : 3200);
}
function hue(s) { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h % 360; }
function coverURL(b, thumb = true) { return `/api/books/${b.id}/cover?v=${Math.floor(b.updated_at || 0)}${thumb ? "&thumb=1" : ""}`; }
/* a thumbnail that failed to load becomes a generated cover instead of an empty box */
window.genCover = function (img) {
  const box = img.closest(".cover");
  if (!box) return;
  box.outerHTML = coverHTML({ title: box.dataset.gt || "", authors: [box.dataset.ga || ""] });
};
function coverHTML(b, thumb = true) {
  if (b.cover) {
    return `<div class="cover"><img loading="lazy" alt="" src="${coverURL(b, thumb)}" onload="this.classList.add('loaded')"></div>`;
  }
  const h = hue(b.title + (b.authors || [])[0]);
  return `<div class="cover"><div class="gen-cover" style="background:linear-gradient(155deg,hsl(${h} 62% 52%),hsl(${(h + 40) % 360} 58% 30%))">
    <b>${esc(b.title)}</b><span>${esc((b.authors || []).join(", "))}</span></div></div>`;
}
function stars(r, label = true) {
  if (!r) return "";
  const full = Math.round(r / 2);
  return `<span class="stars">${"★".repeat(full)}${"☆".repeat(5 - full)}${label ? `<small>${r.toFixed(1)}</small>` : ""}</span>`;
}
/* ── own marks: status, stars (1–10 = half stars), note ── */
const STATUS = { want: ["🔖", "Want to read"], reading: ["📖", "Reading|status"], read: ["✓", "Read|status"] };
function statusLabel(s) { return STATUS[s] ? `${STATUS[s][0]} ${t(STATUS[s][1])}` : ""; }
function myStarsText(r) { if (!r) return ""; return "★".repeat(Math.floor(r / 2)) + (r % 2 ? "½" : ""); }
function starInputHTML(r, id = "my-stars") {
  return `<span class="star-input" id="${id}" role="slider" tabindex="0" aria-label="${esc(t("My rating"))}" aria-valuemin="0" aria-valuemax="10" aria-valuenow="${r || 0}" data-v="${r || 0}">${
    [1, 2, 3, 4, 5].map((i) => `<span class="si" data-i="${i}">★</span>`).join("")}<small class="si-val"></small></span>`;
}
/* paint and wire a star input; onSet(value 0…10) */
function wireStars(el, onSet) {
  if (!el) return;
  const paint = (v) => {
    $$(".si", el).forEach((s) => { const i = Number(s.dataset.i); s.className = "si " + (v >= i * 2 ? "full" : v === i * 2 - 1 ? "half" : ""); });
    $(".si-val", el).textContent = v ? (v / 2).toLocaleString(LANG) + "/5" : t("not rated");
  };
  const at = (e) => { const s = e.target.closest(".si"); if (!s) return null; const r = s.getBoundingClientRect(); return Number(s.dataset.i) * 2 - ((e.clientX - r.left) < r.width / 2 ? 1 : 0); };
  paint(Number(el.dataset.v));
  el.onmousemove = (e) => { const v = at(e); if (v) paint(v); };
  el.onmouseleave = () => paint(Number(el.dataset.v));
  el.onclick = (e) => { let v = at(e); if (!v) return; if (v === Number(el.dataset.v)) v = 0; el.dataset.v = v; el.setAttribute("aria-valuenow", v); paint(v); onSet(v); };
  el.onkeydown = (e) => {
    const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key]; if (!d) return;
    e.preventDefault(); const v = Math.max(0, Math.min(10, Number(el.dataset.v) + d)); el.dataset.v = v; paint(v); onSet(v);
  };
}
/* the filter part of a list URL */
const LIST_KEYS = ["tag", "author", "series", "shelf", "nocover", "status", "stars", "note"];
function listParams(f, params = new URLSearchParams()) { for (const k of LIST_KEYS) if (f[k]) params.set(k, f[k]); return params; }
function filterHash(change) {
  const f = { ...state.filters, ...change };
  const p = { status: f.status, stars: f.stars, note: f.note };
  if (f.shelf) return link(`shelf/${f.shelf}`, p);
  const base = { tag: f.tag, author: f.author, series: f.series, nocover: f.nocover, q: state.q };
  const empty = !Object.values(base).some(Boolean) && !p.status && !p.stars && !p.note;
  return link("library", { ...base, ...p, all: empty ? 1 : "" });  // all filters off → "All books", not home
}
function filterBarHTML() {
  const f = state.filters || {};
  const opt = (v, l, cur) => `<option value="${v}" ${String(cur || "") === v ? "selected" : ""}>${esc(l)}</option>`;
  return `<div class="filter-bar">
    <select id="f-status" class="${f.status ? "on" : ""}" aria-label="${esc(t("Status"))}">${opt("", t("Any status"), f.status)}${Object.keys(STATUS).map((s) => opt(s, statusLabel(s), f.status)).join("")}${opt("none", t("No status"), f.status)}</select>
    <select id="f-stars" class="${f.stars ? "on" : ""}" aria-label="${esc(t("My rating"))}">${opt("", t("Any rating"), f.stars)}${[5, 4, 3, 2, 1].map((n) => opt(String(n), "★".repeat(n) + (n < 5 ? " " + t("or more") : ""), f.stars)).join("")}${opt("0", t("Not rated"), f.stars)}</select>
    <label class="f-note ${f.note ? "on" : ""}"><input type="checkbox" id="f-note" ${f.note ? "checked" : ""}>📝 ${t("With a note")}</label>
  </div>`;
}
function wireFilterBar() {
  $("#f-status")?.addEventListener("change", (e) => { location.hash = filterHash({ status: e.target.value }); });
  $("#f-stars")?.addEventListener("change", (e) => { location.hash = filterHash({ stars: e.target.value }); });
  $("#f-note")?.addEventListener("change", (e) => { location.hash = filterHash({ note: e.target.checked ? "1" : "" }); });
}
/* metadata sources */
const SOURCE_LABELS = { lubimyczytac: "lubimyczytac", openlibrary: "Open Library", googlebooks: "Google Books", hardcover: "Hardcover" };
function srcOfUrl(url) {
  url = url || "";
  if (/lubimyczytac\.pl\//.test(url)) return "lubimyczytac";
  if (/openlibrary\.org\//.test(url)) return "openlibrary";
  if (/books\.google\./.test(url)) return "googlebooks";
  if (/hardcover\.app\//.test(url)) return "hardcover";
  return "";
}
function srcLabel(url) { return SOURCE_LABELS[srcOfUrl(url)] || "lubimyczytac"; }
function metaSources() { return state.stats?.metadata?.sources || ["lubimyczytac"]; }
function sourcesText() { return metaSources().map((s) => SOURCE_LABELS[s]).join(", "); }
function fmtSize(n) { if (!n) return ""; const u = ["B", "KB", "MB", "GB"]; let i = 0; while (n >= 1024 && i < 3) { n /= 1024; i++; } return `${n.toFixed(i ? 1 : 0)} ${u[i]}`; }
function fmtSuffix(f) { return f === "kepub" ? ".kepub.epub" : "." + f; }
function fmtIdx(i) { return i == null ? "" : Number.isInteger(i) ? String(i) : String(i); }
function seriesLabel(b) { if (!b.series) return ""; return b.series_index != null ? `${b.series} #${fmtIdx(b.series_index)}` : b.series; }
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function shelfColor(s) { return s.color || SHELF_COLORS[s.id % SHELF_COLORS.length]; }
function shelfIcon(s, cls = "shelf-icon") { const c = shelfColor(s); return `<span class="${cls}" style="background:${c}29;color:${c}">${esc(s.icon || "📚")}</span>`; }
function initials(name) { return (name || "?").split(/[\s,]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase(); }
function link(route, params) {
  const q = new URLSearchParams(Object.entries(params || {}).filter(([, v]) => v)).toString();
  return `#/${route}${q ? "?" + q : ""}`;
}
function authorLink(name) { return link("author", { name }); }
/* English here on purpose: the Polish layer translates whole phrases like "3 books" (with the right plural form) */
function plural(n, word) { return `${n} ${word}${n === 1 || word.endsWith("s") ? "" : "s"}`; }
function heroTint(color, fallbackSeed) {
  const c = color || `hsl(${hue(fallbackSeed || "")} 45% 40%)`;
  return `background:linear-gradient(135deg, color-mix(in srgb, ${c} 78%, #000), color-mix(in srgb, ${c} 40%, #000))`;
}

/* ───────────────────────── theme ───────────────────────── */
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("bookhoard-theme", t); } catch (e) {}
  $$("[data-theme-set]").forEach((b) => b.classList.toggle("active", b.dataset.themeSet === t));
}

/* ───────────────────────── sidebar ───────────────────────── */
async function loadSidebar() {
  const [shelves, tags, stats] = await Promise.all([api("/api/shelves"), api("/api/facets/tags"), api("/api/stats")]);
  state.shelves = shelves; state.tags = tags; state.stats = stats;
  $("#brand-name").textContent = stats.app_name || "Bookhoard";
  document.title = stats.app_name || "Bookhoard";
  $("#nav-count").textContent = stats.books || "";
  document.body.classList.toggle("no-downloads", !stats.downloads);
  $("#shelf-list").innerHTML = shelves.length
    ? shelves.map((s) => `<a href="#/shelf/${s.id}" data-shelf="${s.id}">${shelfIcon(s)}${esc(s.name)}<span class="count">${s.count}</span></a>`).join("")
    : `<div class="empty">No shelves yet — make one with ＋</div>`;
  const top = [...tags].sort((a, b) => b.count - a.count).slice(0, 24).sort((a, b) => a.name.localeCompare(b.name, "pl"));
  $("#tag-cloud").innerHTML = top.length
    ? top.map((t) => `<a class="chip ${state.filters.tag === t.name ? "active" : ""}" href="${link("library", { tag: t.name })}">${esc(t.name)} <small>${t.count}</small></a>`).join("")
    : `<div class="empty" style="font-size:13px;color:var(--muted);padding:0 4px">Tags appear here as books get them</div>`;
  loadMyCounts();
  $("#bulk-shelf").innerHTML = `<option value="">Add to shelf…</option>` + shelves.map((s) => `<option value="${s.id}">${esc((s.icon || "") + " " + s.name)}</option>`).join("") + `<option value="new">＋ New shelf…</option>`;
  markActiveNav();
}
function markActiveNav() {
  const r = state.route;
  const navRoute = r === "library" && state.filters?.series ? "series" : ({ author: "authors", shelves: "", book: "" }[r] ?? r);
  $$(".nav a").forEach((a) => a.classList.toggle("active", navRoute === a.dataset.nav && !state.filters.shelf));
  $$("#tabbar [data-tab]").forEach((a) => a.classList.toggle("active", navRoute === a.dataset.tab && !state.filters.shelf));
  $$(".shelf-list a").forEach((a) => a.classList.toggle("active", r === "shelf" && String(state.filters.shelf) === a.dataset.shelf));
  const f = state.filters || {}, onlyMine = r === "library" && !f.tag && !f.author && !f.series && !f.nocover && !f.shelf;
  $$("#my-list a").forEach((a) => a.classList.toggle("active", onlyMine && (a.dataset.my === f.status || (a.dataset.my === "stars" && !f.status && !!f.stars))));
  if (onlyMine && (f.status || f.stars)) $$(".nav a").forEach((a) => a.classList.remove("active"));
  $("#settings-btn")?.classList.toggle("active", r === "settings");
}

/* ───────────────────────── router ───────────────────────── */
function parseHash() {
  const h = location.hash.replace(/^#\/?/, "") || "library";
  const [path, qs] = h.split("?");
  const parts = path.split("/");
  return { route: parts[0], id: parts[1], params: Object.fromEntries(new URLSearchParams(qs || "")) };
}
async function router() {
  const { route, id, params } = parseHash();
  state.route = route;
  if (route !== "book" && route !== "read") state.lastListHash = location.hash || "#/library";
  $("#view").onclick = null;
  document.body.classList.toggle("reading", route === "read");
  state.readerKeys = null;
  closeSidebar();
  clearSelection();
  window.scrollTo({ top: 0 });
  if ((route === "discover" || route === "downloads") && state.stats && !state.stats.downloads) {
    $("#view").innerHTML = `<div class="empty-state"><div class="big">⬇</div><h2>${t("Downloads are turned off")}</h2>${t("An admin can turn them on in Settings → Downloads & metadata.")}<br><br><a class="btn" href="#/settings">⚙ ${t("Settings")}</a></div>`;
    return markActiveNav();
  }
  if (route === "discover") return renderDiscover(params);
  if (route === "downloads") return renderDownloads();
  if (route === "settings") return renderSettings(params);
  if (route === "stats") return renderStats(params);
  if (route === "wrapped") return renderWrapped(params);
  if (route === "authors") return renderAuthors();
  if (route === "series") return renderSeriesPage(params);
  if (route === "author") return renderAuthor(params.name || "");
  if (route === "book") return renderBookPage(Number(id));
  if (route === "read") return renderReader(Number(id));
  if (route === "shelves") return renderShelves();
  const mine = { status: params.status, stars: params.stars, note: params.note };
  if (route === "shelf") { state.filters = { shelf: Number(id), ...mine }; return renderLibrary(); }
  state.filters = { tag: params.tag, author: params.author, series: params.series, nocover: params.nocover, all: params.all, ...mine };
  if (params.sort && SORT_OPTIONS.some(([v]) => v === params.sort)) lsSet(`bookhoard-sort-${sortContext()}`, params.sort);
  if (params.q !== undefined) { state.q = params.q; $("#search").value = params.q; }
  return renderLibrary();
}

/* ───────────────────────── rows (horizontal carousels) ───────────────────────── */
function rowSection(title, books, { seeAll = "", icon = "", currentId = null, idx = false, big = false, progress = null, rawTitle = false, action = "" } = {}) {
  if (!books.length) return "";
  const card = (b) => {
    const html = cardHTML(b, { current: b.id === currentId, idx });
    if (!progress || progress[b.id] == null) return html;
    return html.replace('<div class="cover">', `<div class="cover"><div class="read-progress" title="${progress[b.id]}%"><div style="width:${progress[b.id]}%"></div></div>`);
  };
  return `<section class="section"><div class="row-head"><h2>${icon}${rawTitle ? title : esc(title)}</h2>
      ${action}${seeAll ? `<a class="see-all" href="${seeAll}">See all</a>` : ""}
      <div class="row-nav" ${seeAll || action ? "" : 'style="margin-left:auto"'}><button class="icon-btn" data-scroll="-1" aria-label="Scroll left">‹</button><button class="icon-btn" data-scroll="1" aria-label="Scroll right">›</button></div></div>
    <div class="row-scroll ${big ? "big" : ""}">${books.map(card).join("")}</div></section>`;
}

/* ───────────────────────── library & home ───────────────────────── */

/* sorting: remembered separately for the library, series pages and shelves */
const SORT_OPTIONS = [["added", "Recently added"], ["title", "Title A–Z"], ["title_desc", "Title Z–A"], ["author", "Author (surname)"],
  ["author_first", "Author (first name)"], ["series", "Series and volume"], ["published_desc", "Newest first (publication)"],
  ["published_asc", "Oldest first (publication)"], ["rating", "Rating"], ["mine", "My rating"], ["pages", "Longest first"]];
function isHomeView() { const f = state.filters || {}; return !f.shelf && !f.tag && !f.author && !f.series && !f.nocover && !f.all && !f.status && !f.stars && !f.note && !state.q; }
function sortContext() { const f = state.filters || {}; return f.series ? "series" : f.shelf ? "shelf" : "library"; }
function currentSort() {
  const ctx = sortContext();
  const def = { series: "series", shelf: "shelf", library: "added" }[ctx];
  return lsGet(`bookhoard-sort-${ctx}`, ctx === "library" ? lsGet("bookhoard-sort", def) : def);
}
function sortSelectHTML() {
  const cur = currentSort();
  const opts = sortContext() === "shelf" ? [["shelf", "Shelf order"], ...SORT_OPTIONS] : SORT_OPTIONS;
  return `<label class="sort-pick"><span>${t("Sort by")}</span><select id="sort">${opts.map(([v, l]) => `<option value="${v}" ${v === cur ? "selected" : ""}>${esc(t(l))}</option>`).join("")}</select></label>`;
}
function wireSort() {
  const sel = $("#sort"); if (!sel) return;
  sel.onchange = () => { lsSet(`bookhoard-sort-${sortContext()}`, sel.value); renderLibrary(); };
}
function libraryHeader() {
  const f = state.filters;
  if (f.shelf) {
    const s = state.shelves.find((x) => x.id === f.shelf) || { id: f.shelf, name: "Shelf", covers: [] };
    const covers = (s.covers || []).slice(0, 4);
    const mosaic = covers.map((id) => `<img src="/api/books/${id}/cover?thumb=1" alt="">`).join("") + "<div></div>".repeat(Math.max(0, 4 - covers.length));
    return `<div class="hero" style="${heroTint(shelfColor(s))}">
      ${covers.length ? `<div class="hero-bg" style="background-image:url('/api/books/${covers[0]}/cover?thumb=1')"></div>` : ""}
      <div class="hero-inner"><div class="mosaic">${mosaic}</div><div>
        <div class="kicker">Bookshelf</div><h1>${esc((s.icon || "📚") + " " + s.name)}</h1>
        <div class="sub">${s.description ? esc(s.description) + " · " : ""}<span id="count-label"></span>${currentSort() === "shelf" ? " · drag covers to reorder" : ""}</div>
        ${(s.tags || []).length ? `<div class="sub">🏷 ${esc(t("Automatically: books tagged {0}", s.tags.join(", ")))}</div>` : ""}
        <div class="hero-actions"><button class="btn" id="edit-shelf">Edit shelf</button><a class="btn" href="#/shelves">All shelves</a>${sortSelectHTML()}</div>
        ${filterBarHTML()}
      </div></div></div>`;
  }
  let title = "Library", crumb = "";
  if (f.all) title = "All books";
  if (f.tag) { title = f.tag; crumb = "Tag"; }
  if (f.author) { title = an(f.author); crumb = "Author"; }
  if (f.series) { title = f.series; crumb = "Series"; }
  if (f.nocover) { title = "Books without a cover"; crumb = "Filter"; }
  if (!crumb && f.status && STATUS[f.status]) { title = t(STATUS[f.status][1]); crumb = t("My books"); }
  else if (!crumb && f.status === "none") { title = t("No status"); crumb = t("My books"); }
  else if (!crumb && (f.stars || f.note)) { title = f.note && !f.stars ? t("With a note") : t("My ratings"); crumb = t("My books"); }
  if (state.q && !crumb) { title = `“${state.q}”`; crumb = "Search"; }
  const unmatched = state.stats.unmatched;
  return `<div class="view-head"><div>
      ${crumb ? `<div class="sub" style="margin:0 0 4px">${crumb} · <a href="#/library" style="color:var(--accent);font-weight:600">clear</a></div>` : f.all ? `<div class="sub" style="margin:0 0 4px"><a href="#/library" style="color:var(--accent);font-weight:600">‹ Library</a></div>` : ""}
      <h1>${esc(title)}</h1><div class="sub" id="count-label"></div>${isHomeView() ? "" : filterBarHTML()}</div>
      <div class="actions">${isHomeView() ? "" : `<button class="btn" id="select-all">☑ ${t("Select all")}</button>` + sortSelectHTML()}${!crumb && state.stats.no_cover ? `<a class="btn admin-only" href="#/library?nocover=1">🖼 ${state.stats.no_cover} without a cover</a>` : ""}${f.author ? `<a class="btn" href="${authorLink(f.author)}">Author page</a>` : ""}${!crumb && unmatched ? `<button class="btn admin-only" id="match-all" title="${esc(t("Look up metadata ({0}) for books never matched", sourcesText()))}">✦ ${t("Match {0} books", unmatched)}</button>` : ""}</div></div>`;
}
function readingProgress() {
  const out = [];
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      const m = /^bookhoard-pos-(\d+)$/.exec(k || "");
      if (!m) continue;
      const v = JSON.parse(localStorage.getItem(k) || "{}");
      if (v.at && (v.pct ?? 0) < 98) out.push({ id: Number(m[1]), at: v.at, pct: v.pct ?? 0 });
    }
  } catch (e) { /* storage unavailable */ }
  return out.sort((a, b) => b.at - a.at);
}
let _progTimer = null, _progLast = {};
function reportProgress(bookId, frac) {
  // the web reader's position for this user (stats, other devices); sent after 8 s without page turns
  if (!(frac >= 0) || Math.abs(frac - (_progLast[bookId] ?? -1)) < 0.004) return;
  clearTimeout(_progTimer);
  _progTimer = setTimeout(() => {
    _progLast[bookId] = frac;
    api(`/api/reading/${bookId}`, { method: "PUT", json: { percentage: Math.min(1, frac) } }).catch(() => {});
  }, 8000);
}
function clearReadingProgress() {
  try {
    const keys = [];
    for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (/^bookhoard-pos-\d+$/.test(k || "")) keys.push(k); }
    keys.forEach((k) => localStorage.removeItem(k));
  } catch (e) { /* storage unavailable */ }
}
function homeLayout() {
  let saved = {};
  try { saved = JSON.parse(lsGet("bookhoard-home", "{}")); } catch (e) {}
  const all = [{ key: "continue", label: "Continue reading" }, { key: "recent", label: "Recently added" },
    { key: "series", label: "Series|page" }, { key: "authors", label: "Authors" }, { key: "all", label: "All books" }];
  const order = saved.order || [];
  const known = all.filter((r) => order.includes(r.key)).sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
  const rest = all.filter((r) => !order.includes(r.key));
  const hidden = new Set(saved.hidden || []);
  return [...known, ...rest].map((r) => ({ ...r, hidden: hidden.has(r.key) }));
}
function saveHomeLayout(rows) {
  lsSet("bookhoard-home", JSON.stringify({ order: rows.map((r) => r.key), hidden: rows.filter((r) => r.hidden).map((r) => r.key) }));
}
async function fillHomeRows() {
  const box = $("#home-rows");
  if (!box) return;
  const rows = homeLayout().filter((r) => !r.hidden);
  const parts = await Promise.all(rows.map(async (r) => {
    try {
      if (r.key === "recent") return rowSection(t("Recently added"), (await api("/api/books?sort=added&limit=20")).books, { big: true, seeAll: link("library", { all: 1, sort: "added" }) });
      if (r.key === "all") {
        const d = await api(`/api/books?sort=${encodeURIComponent(lsGet("bookhoard-sort-library", "added"))}&limit=20`);
        return rowSection(`${t("All books")} <small class="row-count">${esc(t(plural(d.total, "book")))}</small>`, d.books, { seeAll: link("library", { all: 1 }), rawTitle: true });
      }
      if (r.key === "continue") {
        // the server's list (KOReader sync + the web reader, for this user) plus this browser's positions
        const srv = await api("/api/reading?limit=20").catch(() => ({ in_progress: [], finished: [] }));
        const done = new Set(srv.finished || []);
        const items = srv.in_progress.map((b) => ({ id: b.id, at: b.reading.updated_at * 1000, pct: Math.round(b.reading.percentage * 100), book: b }));
        for (const p of readingProgress()) {
          if (done.has(p.id)) continue;
          const have = items.find((x) => x.id === p.id);
          if (!have) items.push(p); else if (p.at > have.at) Object.assign(have, { at: p.at, pct: p.pct });
        }
        items.sort((a, b) => b.at - a.at);
        const prog = items.slice(0, 12);
        if (!prog.length) return "";
        const books = (await Promise.all(prog.map((p) => p.book || api(`/api/books/${p.id}`).catch(() => null)))).filter(Boolean);
        const pct = Object.fromEntries(prog.map((p) => [p.id, p.pct]));
        return rowSection(t("Continue reading"), books, { progress: pct, action: `<button type="button" class="see-all link-like" id="clear-reading">${t("Clear all")}</button>` });
      }
      if (r.key === "series") {
        const list = (await api("/api/series")).sort((a, b) => b.added - a.added).slice(0, 20);
        return list.length ? rowShell(t("Series|page"), "#/series", list.map(seriesCardHTML).join(""), "series-row") : "";
      }
      if (r.key === "authors") {
        const { authors } = await api("/api/authors");
        const top = [...authors].sort((a, b) => b.count - a.count).slice(0, 20);
        return top.length ? rowShell(t("Authors"), "#/authors", top.map((a) => `<a class="author-tile" href="${authorLink(a.name)}">${portraitHTML(a)}<div class="n">${esc(an(a.name))}</div><div class="c">${esc(t(plural(a.count, "book")))}</div></a>`).join(""), "author-row") : "";
      }
    } catch (e) { return ""; }
    return "";
  }));
  if (!$("#home-rows")) return;
  box.innerHTML = parts.join("") || emptyState({});
  $("#clear-reading")?.addEventListener("click", async () => {
    if (!(await confirmModal(t("Clear “Continue reading”?"), t("All books leave this row and their reading positions are reset (finished books keep their status)."), t("Clear all")))) return;
    clearReadingProgress();
    await api("/api/reading", { method: "DELETE" }).catch(() => {});
    toast(t("Reading positions cleared"));
    fillHomeRows();
  });
}
function missingCardHTML(v, author) {
  if (v.pseudonym) author = v.pseudonym;  // search for it under the name it was published as
  const dl = state.stats.downloads && state.me?.is_admin !== false;
  const href = !dl ? (v.url || "#") : link("discover", state.stats.shelfmark ? { title: v.title, ...(author ? { author } : {}) } : { q: [v.title, author].filter(Boolean).join(" ") });
  const seriesNote = v.series ? `${v.series}${v.index != null ? " #" + fmtIdx(v.index) : ""}` : "";
  return `<a class="card missing" href="${esc(href)}" target="_blank" rel="noopener" title="${esc(!dl ? t("Open on lubimyczytac") : state.stats.shelfmark ? t("Search for it in Shelfmark") : t("Search for it in Discover"))}">
    ${v.index != null ? `<span class="pill series">#${esc(fmtIdx(v.index))}</span>` : ""}
    <div class="cover">${v.cover_url ? `<img loading="lazy" src="${esc(v.cover_url)}" referrerpolicy="no-referrer" alt="" onload="this.classList.add('loaded')">` : ""}<span class="find">${dl ? "🔎 " + t("Find") : "↗ lubimyczytac"}</span></div>
    <div class="card-title">${esc(v.title)}</div><div class="card-author">${esc(v.pseudonym ? t("as {0}", v.pseudonym) : seriesNote || authorsText(v.authors, ""))}</div></a>`;
}
async function renderAuthorMissing(name, refresh = false) {
  const host = $("#author-missing");
  if (!host) return;
  host.innerHTML = `<div class="loading"><span class="spinner"></span> ${t("Looking for this author's other books on lubimyczytac…")}</div>`;
  let d;
  try { d = await api("/api/authors/missing?" + new URLSearchParams({ name, ...(refresh ? { refresh: 1 } : {}) })); }
  catch (e) { host.innerHTML = `<div class="hint">${esc(e.message)}</div>`; return; }
  if (!$("#author-missing") || state.route !== "author") return;
  if (!d.enabled) { host.remove(); return; }
  if (!d.available) { host.innerHTML = `<div class="hint">${esc(t(d.reason || ""))}</div>`; return; }
  host.innerHTML = `<div class="row-head"><h2>${d.missing.length ? t("Books you don't have") + ` <small class="row-count">${d.missing.length}</small>` : "✓ " + t("You have every book lubimyczytac lists")}</h2>
      <button class="icon-btn" id="am-refresh" title="${esc(t("Check again"))}" style="margin-left:auto">⟳</button></div>
    ${d.other_languages ? `<div class="hint" style="margin:-4px 0 10px">${esc(t("{0} editions in other languages are not shown (Settings → Polish books only).", d.other_languages))}</div>` : ""}
    ${d.missing.length ? `<div class="grid missing-grid">${d.missing.map((v) => missingCardHTML(v, name)).join("")}</div>` : ""}`;
  $("#am-refresh").onclick = () => renderAuthorMissing(name, true);
}
async function renderMissingVolumes(name, refresh = false) {
  let host = $("#missing-vols");
  if (!host) {
    $("#more")?.insertAdjacentHTML("afterend", `<section class="missing-vols" id="missing-vols"><div class="loading"><span class="spinner"></span> ${t("Checking the series on lubimyczytac…")}</div></section>`);
    host = $("#missing-vols");
  } else host.innerHTML = `<div class="loading"><span class="spinner"></span></div>`;
  let d;
  try { d = await api("/api/series/missing?" + new URLSearchParams({ name, ...(refresh ? { refresh: 1 } : {}) })); }
  catch (e) { host.innerHTML = `<div class="hint">${esc(e.message)}</div>`; return; }
  if (!$("#missing-vols") || state.filters.series !== name) return;
  if (!d.enabled) { host.remove(); return; }
  if (!d.available) { host.innerHTML = `<div class="hint">${esc(t(d.reason || ""))}</div>`; return; }
  const sub = $("#count-label");
  if (sub && d.total) sub.textContent = t("{0} of {1} volumes in your library", d.owned, d.total);
  const author = (d.volumes.find((v) => v.authors?.length) || {}).authors?.[0] || "";
  host.innerHTML = `<div class="row-head"><h2>${d.missing.length ? t("Missing volumes") + ` <small class="row-count">${d.missing.length}</small>` : "✓ " + t("You have the whole series")}</h2>
      <a class="see-all" href="${esc(d.url)}" target="_blank" rel="noopener">lubimyczytac ↗</a>
      <button class="icon-btn" id="mv-refresh" title="${esc(t("Check again"))}">⟳</button></div>
    ${d.missing.length ? `<div class="grid missing-grid">${d.missing.map((v) => missingCardHTML({ ...v, series: null }, v.authors?.[0] || author)).join("")}</div>` : ""}`;
  $("#mv-refresh").onclick = () => renderMissingVolumes(name, true);
}
function rowShell(title, seeAll, inner, cls = "") {
  return `<section class="section"><div class="row-head"><h2>${esc(title)}</h2>
      <a class="see-all" href="${seeAll}">See all</a>
      <div class="row-nav"><button class="icon-btn" data-scroll="-1" aria-label="Scroll left">‹</button><button class="icon-btn" data-scroll="1" aria-label="Scroll right">›</button></div></div>
    <div class="row-scroll ${cls}">${inner}</div></section>`;
}
function seriesCardHTML(s) {
  const covers = s.covers.length ? s.covers : [s.first];
  const h = hue(s.name);
  return `<a class="series-card" href="${link("library", { series: s.name })}">
    <div class="series-stack" style="--h:${h}">${covers.slice(0, 3).reverse().map((id, i, arr) => `<img loading="lazy" src="/api/books/${id}/cover?thumb=1" alt="" style="--i:${arr.length - 1 - i}" onerror="this.remove()">`).join("")}</div>
    <div class="n">${esc(s.name)}</div><div class="c">${esc(s.author ? an(s.author) + " · " : "")}${s.total && s.total > s.count ? `<span class="have-of">${esc(t("{0} of {1}", s.count, s.total))}</span>` : esc(t(plural(s.count, "book")))}</div></a>`;
}
async function renderSeriesPage(params = {}) {
  markActiveNav();
  const sort = params.sort || lsGet("bookhoard-sort-serieslist", "name");
  $("#view").innerHTML = `<div class="view-head"><div><h1>${t("Series|page")}</h1><div class="sub" id="count-label"></div></div>
    <div class="actions"><label class="sort-pick"><span>${t("Sort by")}</span><select id="series-sort">${[["name", "Name A–Z"], ["count", "Most books"], ["added", "Recently added"], ["author", "Author (surname)"]].map(([v, l]) => `<option value="${v}" ${v === sort ? "selected" : ""}>${esc(t(l))}</option>`).join("")}</select></label></div></div>
    <div id="series-grid"><div class="loading"><span class="spinner"></span></div></div>`;
  let list;
  try { list = await api("/api/series"); } catch (e) { $("#series-grid").innerHTML = `<div class="notice">${esc(e.message)}</div>`; return; }
  if (state.route !== "series") return;
  const cmp = {
    name: (a, b) => a.name.localeCompare(b.name, "pl", { sensitivity: "base" }),
    count: (a, b) => b.count - a.count || a.name.localeCompare(b.name, "pl"),
    added: (a, b) => b.added - a.added,
    author: (a, b) => surnameFirst(a.author || "").localeCompare(surnameFirst(b.author || ""), "pl") || a.name.localeCompare(b.name, "pl"),
  }[sort] || ((a, b) => 0);
  list.sort(cmp);
  $("#count-label").textContent = t(plural(list.length, "series"));
  $("#series-grid").innerHTML = list.length ? `<div class="series-grid">${list.map(seriesCardHTML).join("")}</div>`
    : `<div class="empty-state"><div class="big">📖</div><h2>${t("No series yet")}</h2>${t("Books get a series from lubimyczytac or when you edit them.")}</div>`;
  $("#series-sort").onchange = (e) => { lsSet("bookhoard-sort-serieslist", e.target.value); renderSeriesPage(); };
}
async function renderLibrary(append = false) {
  const view = $("#view");
  const f = state.filters;
  const isHome = isHomeView();
  if (!append) {
    state.offset = 0;
    if (isHome) {
      view.innerHTML = libraryHeader() + `<div id="home-rows"><div class="loading"><span class="spinner"></span></div></div>`;
      $("#match-all")?.addEventListener("click", matchAll);
      $("#count-label") && ($("#count-label").textContent = plural(state.stats.books || 0, "book"));
      markActiveNav();
      fillHomeRows(); repairBanner();
      return;
    }
    view.innerHTML = libraryHeader() +
      `<div id="books" class="${state.view}">${'<div class="card skeleton"><div class="cover"></div></div>'.repeat(state.view === "grid" ? 12 : 0)}</div><div class="more" id="more"></div>`;
    $("#edit-shelf")?.addEventListener("click", () => editShelf(state.shelves.find((s) => s.id === f.shelf)));
    $("#match-all")?.addEventListener("click", matchAll);
    $("#select-all")?.addEventListener("click", selectAll);
    wireSort(); wireFilterBar();
  }
  markActiveNav();
  const params = listParams(f, new URLSearchParams({ q: state.q, sort: currentSort(), offset: state.offset, limit: PAGE }));
  let data;
  try { data = await api("/api/books?" + params); } catch (e) { view.innerHTML = `<div class="empty-state"><h2>Couldn't load books</h2>${esc(e.message)}</div>`; return; }
  state.books = append ? state.books.concat(data.books) : data.books;
  state.total = data.total;
  $("#count-label") && ($("#count-label").textContent = plural(data.total, "book"));
  const box = $("#books");
  if (!box) return;
  if (!state.books.length) {
    box.className = "";
    box.innerHTML = emptyState(f);
    $("#more").innerHTML = "";
    return;
  }
  box.className = state.view;
  if (!append && f.series && state.stats.show_missing_volumes) renderMissingVolumes(f.series);
  const html = data.books.map((b) => state.view === "grid" ? cardHTML(b) : rowHTML(b)).join("");
  if (append) box.insertAdjacentHTML("beforeend", html); else box.innerHTML = html;
  // endless scrolling: the next page loads when you get near the bottom
  const more = $("#more");
  more.innerHTML = state.books.length < state.total ? `<span class="spinner"></span>` : "";
  state.moreObserver?.disconnect();
  if (state.books.length < state.total) {
    state.moreObserver = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting) && !state.loadingMore) {
        state.moreObserver.disconnect();
        state.loadingMore = true;
        state.offset += PAGE;
        renderLibrary(true).finally(() => { state.loadingMore = false; });
      }
    }, { rootMargin: "600px" });
    state.moreObserver.observe(more);
  }
}
function emptyState(f) {
  if (f.shelf) return `<div class="empty-state"><div class="big">🪵</div><h2>This shelf is empty</h2>Drag books onto the shelf in the sidebar, or open a book and tick this shelf.</div>`;
  if (state.q || f.tag || f.author || f.series || f.status || f.stars || f.note) return `<div class="empty-state"><div class="big">🔍</div><h2>Nothing found</h2>Try another search${state.stats.downloads ? ` — or <a href="${link("discover", { q: state.q })}">look for it in Discover</a>` : ""}.</div>`;
  return `<div class="empty-state"><div class="big">📚</div><h2>Your library is empty</h2>Drop e-book files anywhere on this page${state.stats.downloads ? `, put them in the ingest folder, or <a href="#/discover">discover books</a>` : " or put them in the ingest folder"}.</div>`;
}
function cardHTML(b, { current = false, idx = false } = {}) {
  const sel = state.selected.has(b.id);
  return `<div class="card ${sel ? "selected" : ""} ${current ? "current" : ""}" tabindex="0" draggable="true" data-book="${b.id}">
    ${!idx && b.series ? `<span class="pill series">${esc(b.series_index != null ? "#" + fmtIdx(b.series_index) : "▤")}</span>` : ""}
    ${b.mine?.rating ? `<span class="pill mine" title="${esc(t("My rating"))}">${myStarsText(b.mine.rating)}</span>` : b.rating ? `<span class="pill">★ ${b.rating.toFixed(1)}</span>` : ""}
    <span class="select-box" data-select="${b.id}">${sel ? "✓" : ""}</span>
    ${markBadge(idx && b.series_index != null ? coverHTML(b).replace('<div class="cover">', `<div class="cover"><span class="idx">${esc(fmtIdx(b.series_index))}</span>`) : coverHTML(b), b)}
    <div class="card-title" title="${esc(b.title)}">${esc(b.title)}</div>
    <div class="card-author">${esc(authorsText(b.authors))}</div>
    ${(b.formats || "").includes(",") ? `<div class="card-fmts">${esc(b.formats.split(",").join(" · ").toUpperCase())}</div>` : ""}
  </div>`;
}
function markBadge(html, b) {
  const s = b.mine?.status;
  const badges = (STATUS[s] ? `<span class="mark-badge s-${s}" title="${esc(t(STATUS[s][1]))}">${STATUS[s][0]}</span>` : "") +
    (b.mine?.note ? `<span class="mark-badge note" title="${esc(t("With a note"))}">📝</span>` : "");
  return badges ? html.replace('<div class="cover">', `<div class="cover"><span class="mark-badges">${badges}</span>`) : html;
}
function rowHTML(b) {
  return `<div class="row" data-book="${b.id}" draggable="true">${coverHTML(b)}
    <div><div class="t">${esc(b.title)}</div><div class="m">${esc(seriesLabel(b))}</div></div>
    <div class="m">${esc(authorsText(b.authors, ""))}</div>
    <div class="m hide-m">${esc((b.tags || []).slice(0, 3).join(", "))}</div>
    <div class="m hide-m">${b.mine?.rating ? `<span class="my-stars" title="${esc(t("My rating"))}">${myStarsText(b.mine.rating)}</span>` : b.rating ? "★ " + b.rating.toFixed(1) : ""}${STATUS[b.mine?.status] ? ` <span title="${esc(t(STATUS[b.mine.status][1]))}">${STATUS[b.mine.status][0]}</span>` : ""}</div>
    <div class="fmt">${esc((b.formats || b.format).split(",").join(" · "))}</div></div>`;
}

/* selection */
function toggleSelect(id) {
  state.selected.has(id) ? state.selected.delete(id) : state.selected.add(id);
  $$(`.card[data-book="${id}"]`).forEach((card) => { card.classList.toggle("selected", state.selected.has(id)); $(".select-box", card).textContent = state.selected.has(id) ? "✓" : ""; });
  updateBulk();
}
async function selectAll() {
  const btn = $("#select-all");
  if (state.selectedAll) return clearSelection();
  const f = state.filters, params = listParams(state.filters, new URLSearchParams({ q: state.q }));
  btn.disabled = true;
  try {
    const { ids } = await api("/api/books/ids?" + params);
    ids.forEach((id) => state.selected.add(id));
    $$(".card[data-book]").forEach((card) => {
      if (state.selected.has(Number(card.dataset.book))) { card.classList.add("selected"); const box = $(".select-box", card); if (box) box.textContent = "✓"; }
    });
    state.selectedAll = true;
    updateBulk();
  } catch (e) { toast(e.message, true); }
  btn.disabled = false;
}
async function embedCoversDialog() {
  const ids = [...state.selected];
  const ok = await new Promise((resolve) => {
    const dlg = $("#modal"), body = $("#modal-body");
    body.onsubmit = (e) => e.preventDefault(); body.onkeydown = null; body.dataset.view = "embed-covers";
    body.innerHTML = `<h2>${t("Save covers to files")}</h2>
      <p>${esc(t("The covers shown in Bookhoard are written into the EPUB/KEPUB files of {0}.", t(plural(ids.length, "book"))))}</p>
      <label class="check"><input type="checkbox" id="ec-force"> ${t("Also replace covers in files that are sharper than Bookhoard's")}</label>
      <p class="hint">${t("Unticked, a file keeps its own cover when it has a noticeably higher resolution.")}</p>
      <div class="modal-actions"><button type="button" class="btn" data-x>${t("Cancel")}</button><button type="button" class="btn primary" data-ok>${t("Save covers")}</button></div>`;
    $("[data-x]", body).onclick = () => { dlg.close(); resolve(null); };
    $("[data-ok]", body).onclick = () => { const force = $("#ec-force", body).checked; dlg.close(); resolve({ force }); };
    dlg.showModal();
  });
  if (!ok) return;
  try { await api("/api/books/covers/embed", { method: "POST", json: { book_ids: ids, force: ok.force } }); }
  catch (e) { return toast(e.message, true); }
  clearSelection();
  const note = document.createElement("div");
  note.className = "toast"; $("#toasts").append(note);
  for (;;) {
    let st;
    try { st = await api("/api/books/covers/embed"); } catch (e) { break; }
    note.textContent = t("Saving covers to files… {0}/{1}", st.done, st.total);
    if (!st.running) {
      note.remove();
      toast(t("Covers saved in {0} books", st.written) + (st.kept ? " · " + t("{0} kept their sharper cover", st.kept) : "")
        + (st.skipped ? " · " + t("{0} skipped (no cover or no EPUB)", st.skipped) : "") + (st.failed ? " · " + t("{0} failed", st.failed) : ""), !!st.failed);
      break;
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
}
function clearSelection() {
  state.selectedAll = false; state.selected.clear(); $$(".card.selected").forEach((c) => { c.classList.remove("selected"); $(".select-box", c).textContent = ""; }); updateBulk(); }
function updateBulk() {
  const n = state.selected.size;
  $("#bulkbar").hidden = n === 0;
  $("#bulk-count").textContent = `${n} selected`;
  if (n === 0) state.selectedAll = false;
  const sa = $("#select-all");
  if (sa) sa.innerHTML = state.selectedAll ? `☐ ${t("Deselect all")}` : `☑ ${t("Select all")}`;
  $("#bulk-merge").hidden = n < 2;
  $$("#books, .row-scroll").forEach((el) => el.classList.toggle("selecting", n > 0));
}

/* ───────────────────────── shelves ───────────────────────── */
function renderShelves() {
  markActiveNav();
  const cards = state.shelves.map((s) => {
    const covers = (s.covers || []).slice(0, 3);
    const rot = [-6, 3, 8];
    return `<div class="shelf-card" data-go="#/shelf/${s.id}" style="--shelf:${shelfColor(s)}">
      <div class="collage">${covers.map((id, i) => `<img src="/api/books/${id}/cover?thumb=1" alt="" style="--r:${rot[i]}deg">`).join("")}</div>
      <div class="shade"></div>
      <div class="info"><span class="ic">${esc(s.icon || "📚")}</span><h3>${esc(s.name)}</h3><p>${t(plural(s.count, "book"))}${s.description ? " · " + esc(s.description) : ""}</p></div></div>`;
  }).join("");
  $("#view").innerHTML = `<div class="view-head"><div><h1>Bookshelves</h1><div class="sub">${plural(state.shelves.length, "shelf").replace("shelfs", "shelves")} · drag any book onto a shelf in the sidebar to add it</div></div></div>
    <div class="shelves-grid">${cards}<div class="shelf-card add" id="add-shelf-card">＋ New shelf</div></div>`;
  $("#add-shelf-card").onclick = () => editShelf(null);
}
async function editShelf(shelf, addBookId) {
  const color = shelf ? shelfColor(shelf) : SHELF_COLORS[state.shelves.length % SHELF_COLORS.length];
  const icon = shelf?.icon || "📚";
  const res = await formModal(`<h2>${shelf ? "Edit shelf" : "New bookshelf"}</h2>
    <input name="name" value="${esc(shelf?.name || "")}" placeholder="e.g. To read, Fantasy, Kids" required autofocus>
    <input name="description" value="${esc(shelf?.description || "")}" placeholder="Description (optional)">
    <div class="field-label">${t("Books with tag")}</div>
    <input name="tags" id="shelf-tags" value="${esc((shelf?.tags || []).join(", "))}" placeholder="${esc(t("e.g. fantasy, horror (optional)"))}" autocomplete="off">
    <div class="hint" style="margin:-4px 0 8px">${t("Every book with one of these tags is on this shelf automatically – also ones tagged later. You can still add books by hand.")}</div>
    <div class="field-label">Icon</div>
    <div class="swatches">${SHELF_ICONS.map((ic) => `<label><input type="radio" name="icon" value="${ic}" ${ic === icon ? "checked" : ""}><span>${ic}</span></label>`).join("")}</div>
    <div class="field-label">Colour</div>
    <div class="swatches colors">${SHELF_COLORS.map((c) => `<label><input type="radio" name="color" value="${c}" ${c === color ? "checked" : ""}><span style="background:${c}"></span></label>`).join("")}</div>
    <div class="modal-actions">${shelf ? `<button type="button" class="btn danger" data-delete style="margin-right:auto">Delete shelf</button>` : ""}
      <button value="cancel" class="btn" formnovalidate>Cancel</button><button value="ok" class="btn primary">${shelf ? "Save" : "Create"}</button></div>`,
  (body) => { attachSuggest($("#shelf-tags", body), "tags", ",");
    $("[data-delete]", body)?.addEventListener("click", async () => {
      $("#modal").close("cancel");
      if (await confirmModal("Delete this shelf?", "The books stay in your library.", "Delete shelf")) {
        await api(`/api/shelves/${shelf.id}`, { method: "DELETE" }); toast("Shelf deleted"); await loadSidebar(); location.hash = "#/shelves";
      }
    }); });
  if (!res) return null;
  try {
    let s;
    if (shelf) s = await api(`/api/shelves/${shelf.id}`, { method: "PATCH", json: res });
    else s = await api("/api/shelves", { method: "POST", json: res });
    if (addBookId) await api(`/api/shelves/${s.id}/books`, { method: "POST", json: { book_ids: [addBookId] } });
    await loadSidebar();
    if (addBookId) renderBookPage(addBookId);
    else if (shelf) router(); else location.hash = `#/shelf/${s.id}`;
    toast(shelf ? "Shelf saved" : `Shelf “${s.name}” created`);
    return s;
  } catch (e) { toast(e.message, true); return null; }
}
async function addToShelf(shelfId, ids) {
  try {
    await api(`/api/shelves/${shelfId}/books`, { method: "POST", json: { book_ids: ids } });
    const s = state.shelves.find((x) => x.id === shelfId);
    toast(t("Added {0} to {1}", t(plural(ids.length, "book")), s ? s.name : t("shelf")));
    loadSidebar();
  } catch (e) { toast(e.message, true); }
}

/* ───────────────────────── authors ───────────────────────── */
function surnameFirst(n) {
  n = (n || "").trim().replace(/\s+/g, " ");
  if (!n || n.includes(",")) return n;
  const parts = n.split(" ");
  if (parts.length < 2) return n;
  const particles = new Set(["de", "da", "di", "du", "del", "della", "der", "den", "des", "la", "le", "van", "von", "ten", "ter", "dos", "das"]);
  let i = parts.length - 1;
  while (i > 1 && particles.has(parts[i - 1].toLowerCase())) i--;
  return `${parts.slice(i).join(" ")}, ${parts.slice(0, i).join(" ")}`;
}
function portraitHTML(a) {
  if (a.photo && a.id) return `<div class="portrait"><img loading="lazy" src="/api/authors/${a.id}/photo?v=${a.v || 0}" alt=""></div>`;
  const h = hue(a.name);
  if (a.covers && a.covers.length) {
    const rot = a.covers.length === 1 ? [0] : a.covers.length === 2 ? [-8, 8] : [-12, 0, 12];
    return `<div class="portrait" style="background:linear-gradient(150deg,hsl(${h} 50% 55%),hsl(${(h + 40) % 360} 50% 35%))"><div class="fan">
      ${a.covers.map((id, i) => `<img loading="lazy" src="/api/books/${id}/cover?thumb=1" alt="" style="--r:${rot[i]}deg">`).join("")}</div></div>`;
  }
  return `<div class="portrait" style="background:linear-gradient(150deg,hsl(${h} 55% 55%),hsl(${(h + 40) % 360} 55% 35%))"><span class="initials">${esc(initials(a.name))}</span></div>`;
}
let authorsTimer = null;
async function renderAuthors() {
  markActiveNav();
  clearTimeout(authorsTimer);
  const view = $("#view");
  if (!$("#authors")) {
    view.innerHTML = `<div class="view-head"><div><h1>Authors</h1><div class="sub" id="count-label"></div></div>
      <div class="actions"><span class="job-note" id="author-job"></span><div class="seg" id="author-order"><button data-o="first">First Last</button><button data-o="surname">Last, First</button></div></div></div>
      <div id="authors"><div class="loading"><span class="spinner"></span></div></div>`;
  }
  const { authors, job, todo } = await api("/api/authors");
  if (state.route !== "authors") return;
  $("#count-label").textContent = plural(authors.length, "author");
  const missing = todo ?? authors.filter((a) => a.status === "none").length;
  $("#author-job").innerHTML = job.running
    ? `<span class="spinner"></span> ${t("Looking for author photos {0}/{1}…", job.done, job.total)}`
    : missing ? `<button class="btn" id="fetch-portraits">${t("Find photos for {0} authors now", missing)}</button>` : "";
  $("#fetch-portraits")?.addEventListener("click", async () => { await api("/api/authors/fetch-all", { method: "POST" }); renderAuthors(); });
  const draw = (order) => {
    setNameOrder(order);
    $$("#author-order button").forEach((b) => b.classList.toggle("active", b.dataset.o === order));
    const items = authors.map((a) => ({ ...a, label: order === "surname" ? (a.sort || surnameFirst(a.name)) : a.name }))
      .sort((x, y) => x.label.localeCompare(y.label, "pl", { sensitivity: "base" }));
    let last = "", html = "";
    for (const a of items) {
      const k = (a.label[0] || "#").toLocaleUpperCase("pl");
      if (k !== last) { html += `<div class="letter-tile"><span>${esc(k)}</span></div>`; last = k; }
      html += `<a class="author-tile" href="${authorLink(a.name)}">${portraitHTML(a)}<div class="n">${esc(a.label)}</div><div class="c">${plural(a.count, "book")}</div></a>`;
    }
    $("#authors").innerHTML = items.length ? `<div class="author-grid">${html}</div>` : `<div class="empty-state"><div class="big">✒️</div><h2>No authors yet</h2></div>`;
  };
  $("#author-order").onclick = (e) => { const o = e.target.closest("button")?.dataset.o; if (o) draw(o); };
  draw(state.nameOrder);
  if (job.running) authorsTimer = setTimeout(renderAuthors, 3000);
}
/* "Andrzej Sapkowski (ur. 21 czerwca 1948 w Łodzi) – polski pisarz fantasy, …. Kolejne zdanie."
   → "Polski pisarz fantasy, …": who the author is, in one sentence */
function shortBio(bio, max = 190) {
  let s = String(bio || "").trim().split(/\n\s*\n/)[0].replace(/\s+/g, " ");
  if (!s) return "";
  s = s.replace(/^([^()]{0,80}?)\s*\([^()]{0,120}\)/, "$1");  // "(ur. 1948 w Łodzi)", "(born …)"
  const dash = /^.{0,200}?(?:\)|[^\s(]{2,})\s+[–—-]\s+(.+)$/.exec(s);
  if (dash) s = dash[1];
  const ABBR = /(?:^|\s)(?:ur|zm|m\.in|św|r|tzw|np|ok|dr|prof|im|gen|ks|tj|wł|ang|pol|al|in|St|Jr|Mr|Dr|[A-ZĄĆĘŁŃÓŚŹŻ])\.$/;
  let cut = s.length;
  for (const m of s.matchAll(/[.!?](?=\s+["„(]?[A-ZĄĆĘŁŃÓŚŹŻ0-9])/g)) {
    if (!ABBR.test(s.slice(0, m.index + 1))) { cut = m.index + 1; break; }
  }
  s = s.slice(0, cut).trim();
  if (s.length > max) s = s.slice(0, max).replace(/[\s,;:–-]+\S*$/, "") + "…";
  return s.charAt(0).toUpperCase() + s.slice(1);
}
function penNamesHTML(a) {
  const pens = a.pseudonyms || [], real = a.real_names || [];
  const links = (names) => names.map((n) => `<a href="${authorLink(n)}">${esc(n)}</a>`).join(", ");
  const parts = [];
  if (real.length) parts.push(`${t("Pen name of")} ${links(real)}`);
  if (pens.length) parts.push(`${t("Pen names")}: ${links(pens.map((p) => p.name))}`);
  return `<div class="pen-names">${parts.join(" · ")} <a href="#" id="pen-edit" class="pen-edit" title="${esc(t("Edit pen names"))}">${pens.length ? "✎" : "+ " + t("pen name")}</a></div>`;
}
function penNamesDialog(name, a) {
  const dlg = $("#modal"), body = $("#modal-body");
  body.onsubmit = (e) => e.preventDefault(); body.onkeydown = null; body.dataset.view = "pen-names";
  const current = (a.pseudonyms || []).map((p) => p.name).join(", ");
  body.innerHTML = `<h2>${t("Pen names")}: ${esc(name)}</h2>
    <p class="hint">${t("Names this author also published under, separated by commas. Their books appear on this page too; nothing is renamed.")}</p>
    <label class="field"><input type="text" id="pen-input" value="${esc(current)}" placeholder="Richard Bachman, John Swithen"></label>
    <p class="hint">${a.pseudonyms_manual ? t("Set by hand – automatic lookups won't change it.") : t("Found automatically (Wikidata and the author's bio).")}</p>
    <div class="modal-actions">${a.pseudonyms_manual ? `<button type="button" class="btn" data-auto>${t("Find automatically")}</button>` : ""}
      <button type="button" class="btn" data-x>${t("Cancel")}</button><button type="button" class="btn primary" data-save>${t("Save")}</button></div>`;
  attachSuggest($("#pen-input", body), "authors", ",");
  const send = async (payload) => {
    try { await api("/api/authors/pseudonyms", { method: "PUT", json: { name, ...payload } }); dlg.close(); renderAuthor(name); }
    catch (e) { toast(e.message, true); }
  };
  $("[data-x]", body).onclick = () => dlg.close();
  $("[data-save]", body).onclick = () => send({ pseudonyms: $("#pen-input", body).value.split(",").map((x) => x.trim()).filter(Boolean) });
  $("[data-auto]", body)?.addEventListener("click", () => send({ auto: true }));
  if (!dlg.open) dlg.showModal();
  $("#pen-input", body).focus();
}
async function renderAuthor(name) {
  markActiveNav();
  const view = $("#view");
  view.innerHTML = `<a class="back-link" href="#/authors">‹ Authors</a><div class="loading"><span class="spinner"></span> Loading ${esc(name)}…</div>`;
  let a;
  try { a = await api("/api/authors/profile?" + new URLSearchParams({ name, fetch: "1" })); }
  catch (e) { view.innerHTML = `<div class="empty-state"><h2>Couldn't load author</h2>${esc(e.message)}</div>`; return; }
  if (state.route !== "author") return;
  const first = a.books.find((b) => b.cover);
  const photoUrl = `/api/authors/${a.id}/photo?v=${Math.round(a.fetched_at || 0)}`;
  const bg = a.photo ? photoUrl : first ? coverURL(first) : "";
  const dates = a.born ? (a.died ? `${a.born.slice(0, 4)}–${a.died.slice(0, 4)}` : `born ${a.born.slice(0, 4)}`) : "";
  const groups = {}, standalone = [];
  for (const b of a.books) (b.series ? (groups[b.series] ||= []) : standalone).push(b);
  const portrait = a.photo ? `<img src="${photoUrl}" alt="">` : `<span class="initials">${esc(initials(name))}</span>`;
  const creditText = a.photo && a.photo_source && a.photo_source !== "manual" ? `${t("Photo")}: ${a.photo_source}` : "";
  const short = shortBio(a.bio);
  const credit = short ? `<div class="short-bio">${esc(short)}</div>` : "";
  const bioCredit = a.bio && a.bio_source ? ` <a class="bio-src" href="${esc(a.bio_source)}" target="_blank" rel="noopener">Wikipedia ↗</a>` : "";
  view.innerHTML = `<a class="back-link" href="#/authors">‹ Authors</a>
    <div class="hero author-page" style="${heroTint(first?.cover_color, name)}">
      ${bg ? `<div class="hero-bg" style="background-image:url('${bg}')"></div>` : ""}
      <div class="hero-inner"><div class="portrait-col"><div class="big-portrait" id="author-photo" title="${esc(t("Change photo") + (creditText ? " · " + creditText : ""))}">${portrait}<span class="photo-edit">✎</span></div>${credit}</div><div>
        <div class="kicker">Author</div><h1>${esc(an(name))}</h1>
        <div class="sub">${dates ? esc(dates) + " · " : ""}${t(plural(a.total, "book") + " in your library")}${Object.keys(groups).length ? " · " + plural(Object.keys(groups).length, "series").replace("seriess", "series") : ""}</div>
        ${penNamesHTML(a)}
        ${a.bio && a.bio.length > short.length + 40 ? `<div class="author-bio ${a.bio.length > 360 ? "clamped" : ""}" id="author-bio">${esc(a.bio)}${bioCredit}</div>` : ""}
        <div class="hero-actions">
          ${a.bio && a.bio.length > 360 ? `<button class="btn" id="bio-more">Read more</button>` : ""}
          ${a.lc_url ? `<a class="btn" href="${esc(a.lc_url)}" target="_blank" rel="noopener">lubimyczytac ↗</a>` : ""}
          <a class="btn primary dl-only admin-only" href="${link("discover", state.stats.shelfmark ? { author: name } : { q: name })}" title="${esc(t("Search for this author's books in Discover"))}">🔎 ${state.stats.shelfmark ? t("Search in Shelfmark") : t("Find more books")}</a>
          <button class="btn" id="author-refresh">⟳ ${a.status === "ok" ? "Refresh profile" : "Look up profile"}</button>
        </div>
        ${a.status === "nomatch" ? `<div class="sub" style="margin-top:12px">Not found on lubimyczytac.pl.</div>` : ""}
      </div></div></div>
    ${Object.entries(groups).sort(([x], [y]) => x.localeCompare(y, "pl")).map(([s, books]) => rowSection(s, books, { idx: true, seeAll: link("library", { series: s }) })).join("")}
    ${standalone.length ? `<div class="row-head"><h2>${Object.keys(groups).length ? "Other books" : "Books"}</h2></div><div class="grid">${standalone.map((b) => cardHTML(b)).join("")}</div>` : ""}
    ${(a.pseudonyms || []).filter((p) => p.books.length).map((p) => rowSection(t("As {0}", p.name), p.books, { seeAll: link("library", { author: p.name }) })).join("")}
    ${state.stats.show_missing_author_books ? `<section class="missing-vols" id="author-missing"></section>` : ""}`;
  if (state.stats.show_missing_author_books) renderAuthorMissing(name);
  $("#bio-more")?.addEventListener("click", (e) => { $("#author-bio").classList.remove("clamped"); e.target.remove(); });
  $("#author-photo").onclick = () => authorPhotoDialog(name, a);
  $("#pen-edit")?.addEventListener("click", (e) => { e.preventDefault(); penNamesDialog(name, a); });
  $("#author-refresh").onclick = async (e) => {
    e.target.innerHTML = `<span class="spinner"></span>`;
    await api("/api/authors/refresh", { method: "POST", json: { name } });
    renderAuthor(name);
  };
}

function authorPhotoDialog(name, a) {
  formModal(`<h2>${esc(t("Photo of {0}", an(name)))}</h2>
    <p class="hint">${t("Bookhoard looks on lubimyczytac, Wikidata/Wikimedia Commons and Open Library by itself. If it picked the wrong person or found nothing, set your own picture.")}</p>
    <label class="drop" id="ap-drop"><input type="file" accept="image/*" id="ap-file" hidden><b>${t("Upload an image")}</b><span>${t("Click to choose, or drop an image here")}</span></label>
    <div class="cv-url" style="margin-top:10px"><input id="ap-url" placeholder="${esc(t("…or paste an image address (https://…)"))}"><button type="button" class="btn" id="ap-url-go">${t("Use")}</button></div>
    <div class="cv-row" style="margin-top:10px"><button type="button" class="btn small" id="ap-search">⟳ ${t("Search again")}</button></div>
    <div class="modal-actions"><button value="cancel" class="btn">${t("Close")}</button></div>`,
  (body) => {
    const done = () => { $("#modal").close(); toast(t("Photo updated")); renderAuthor(name); };
    const send = async (opts) => { try { await api("/api/authors/photo", opts); done(); } catch (e) { toast(e.message, true); } };
    const upload = (file) => { if (!file) return; const fd = new FormData(); fd.append("name", name); fd.append("file", file); send({ method: "POST", body: fd }); };
    $("#ap-file", body).onchange = (e) => upload(e.target.files[0]);
    const drop = $("#ap-drop", body);
    drop.addEventListener("dragover", (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.remove("over"); upload(e.dataTransfer.files[0]); });
    $("#ap-url-go", body).onclick = () => { const url = $("#ap-url", body).value.trim(); if (url) send({ method: "POST", json: { name, url } }); };
    $("#ap-url", body).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#ap-url-go", body).click(); } };
    $("#ap-search", body).onclick = async (e) => {
      e.target.innerHTML = `<span class="spinner"></span>`;
      await api("/api/authors/refresh", { method: "POST", json: { name } });
      $("#modal").close(); renderAuthor(name);
    };
  });
}

/* ───────────────────────── reader ───────────────────────── */
const READER_THEMES = {
  light: { bg: "#ffffff", fg: "#1d1d1f", link: "#c0392b" },
  sepia: { bg: "#f4ecd8", fg: "#4b3a2a", link: "#9c4a1a" },
  dark: { bg: "#121212", fg: "#d8d8d8", link: "#ff8a65" },
};
const READER_FONTS = {
  serif: 'Charter, "Iowan Old Style", "Bitstream Charter", Georgia, serif',
  book: '"Palatino Linotype", Palatino, "Book Antiqua", "URW Palladio L", serif',
  sans: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
  mono: '"SF Mono", Menlo, Consolas, "Liberation Mono", monospace',
};
const READER_WIDTHS = { narrow: "32em", normal: "40em", wide: "52em" };
const READER_DEFAULTS = { size: 110, theme: "light", font: "serif", line: 1.65, width: "normal", justify: true };
function readerPrefs() {
  try { return { ...READER_DEFAULTS, ...JSON.parse(localStorage.getItem("bookhoard-reader") || "{}") }; }
  catch (e) { return { ...READER_DEFAULTS }; }
}
function readerNewTab() { return lsGet("bookhoard-reader-newtab", "1") === "1"; }
function readLink(id, label, cls = "btn primary") {
  return `<a class="${cls}" href="#/read/${id}" ${readerNewTab() ? `target="_blank" rel="opener"` : ""}>${label}</a>`;
}
function closeReader(id) {
  // opened in its own tab: close it and you're back where you were
  if (readerNewTab() && (window.opener || history.length <= 1)) {
    window.close();
    setTimeout(() => { if (!window.closed) location.hash = `#/book/${id}`; }, 200);
    return;
  }
  location.hash = `#/book/${id}`;
}
function saveReaderPrefs(p) { try { localStorage.setItem("bookhoard-reader", JSON.stringify(p)); } catch (e) {} }
async function renderReader(id) {
  document.body.classList.add("reading");
  const view = $("#view");
  view.innerHTML = `<div class="reader"><div class="loading"><span class="spinner"></span> Opening…</div></div>`;
  let info;
  try { info = await api(`/api/books/${id}/reader`); }
  catch (e) { view.innerHTML = `<div class="reader"><div class="empty-state"><h2>Can't preview this book</h2>${esc(e.message)}<p><a href="#/book/${id}">‹ Back to the book</a></p></div></div>`; return; }
  if (info.kind === "pdf") {
    view.innerHTML = `<div class="reader"><div class="reader-bar"><a class="icon-btn" href="#/book/${id}" id="r-close" title="Close" aria-label="Close">‹</a>
      <div class="reader-title">${esc(info.title)}</div></div><iframe class="reader-frame pdf" src="${info.url}" title="${esc(info.title)}"></iframe></div>`;
    $("#r-close").onclick = (e) => { e.preventDefault(); closeReader(id); };
    document.title = info.title;
    return;
  }
  const prefs = readerPrefs();
  const posKey = `bookhoard-pos-${id}`;
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(posKey) || "{}"); } catch (e) {}
  const spine = info.spine;
  const toc = info.toc;
  const base = `/read/${id}/`;
  let idx = Math.max(0, spine.indexOf(saved.href));
  const tocOpts = toc.map((t, i) => `<option value="${i}">${"\u00a0\u00a0".repeat(t.depth)}${esc(t.label || "—")}</option>`).join("");
  view.innerHTML = `<div class="reader" data-theme="${prefs.theme}">
    <div class="reader-bar">
      <a class="icon-btn" href="#/book/${id}" id="r-close" title="Close (Esc)" aria-label="Close">‹</a>
      <div class="reader-title">${esc(info.title)}</div>
      <select id="r-toc" title="Contents">${tocOpts}</select>
      <div class="reader-tools">
        <button class="icon-btn" id="r-smaller" title="Smaller text" aria-label="Smaller text">A−</button>
        <button class="icon-btn" id="r-bigger" title="Bigger text" aria-label="Bigger text">A+</button>
        <div class="seg" id="r-theme">${Object.keys(READER_THEMES).map((t) => `<button data-t="${t}" class="${t === prefs.theme ? "active" : ""}">${t[0].toUpperCase() + t.slice(1)}</button>`).join("")}</div>
        <button class="icon-btn" id="r-more" title="Font and layout" aria-label="Font and layout">Aa</button>
      </div>
      <div class="reader-pop" id="r-pop" hidden>
        <label class="r-theme-pick">${t("Theme")}<select id="r-theme-sel">${Object.keys(READER_THEMES).map((x) => `<option value="${x}" ${x === prefs.theme ? "selected" : ""}>${t(x[0].toUpperCase() + x.slice(1))}</option>`).join("")}</select></label>
        <label>Font<select id="r-font">${Object.keys(READER_FONTS).map((f) => `<option value="${f}" ${f === prefs.font ? "selected" : ""}>${{ serif: "Serif", book: "Book (Palatino)", sans: "Sans-serif", mono: "Monospace" }[f]}</option>`).join("")}</select></label>
        <label>Line spacing<select id="r-line">${[1.4, 1.65, 1.9, 2.2].map((v) => `<option value="${v}" ${v === Number(prefs.line) ? "selected" : ""}>${{ 1.4: "Tight", 1.65: "Normal", 1.9: "Relaxed", 2.2: "Wide" }[v]}</option>`).join("")}</select></label>
        <label>Page width<select id="r-width">${Object.keys(READER_WIDTHS).map((w) => `<option value="${w}" ${w === prefs.width ? "selected" : ""}>${{ narrow: "Narrow", normal: "Normal", wide: "Wide" }[w]}</option>`).join("")}</select></label>
        <label class="chk"><input type="checkbox" id="r-justify" ${prefs.justify ? "checked" : ""}> Justify text</label>
      </div>
    </div>
    <iframe class="reader-frame" id="r-frame" sandbox="allow-same-origin" title="${esc(info.title)}"></iframe>
    <div class="reader-foot">
      <button class="btn" id="r-prev">‹ Previous</button>
      <div class="reader-progress"><div class="progress"><div id="r-bar"></div></div><span id="r-pos"></span></div>
      <button class="btn" id="r-next">Next ›</button>
    </div></div>`;
  const frame = $("#r-frame");
  const styleFor = () => {
    const t = READER_THEMES[prefs.theme];
    return `html { font-size: ${prefs.size}% !important; background: ${t.bg} !important; }
      body { max-width: ${READER_WIDTHS[prefs.width] || "40em"} !important; margin: 0 auto !important; padding: ${innerWidth < 600 ? "1.3em 1.1em 4em" : "2.2em 1.6em 4em"} !important; line-height: ${prefs.line} !important;
             background: ${t.bg} !important; color: ${t.fg} !important; font-family: ${READER_FONTS[prefs.font] || READER_FONTS.serif} !important; }
      body p, body div, body span, body li { font-family: inherit !important; line-height: inherit !important; }
      body * { color: inherit !important; background-color: transparent !important; }
      a, a * { color: ${t.link} !important; }
      img, svg, image { max-width: 100% !important; height: auto !important; }
      p { text-align: ${prefs.justify ? "justify" : "start"} !important; hyphens: auto; }`;
  };
  const applyStyle = () => {
    const doc = frame.contentDocument;
    if (!doc || !doc.documentElement) return;
    let st = doc.getElementById("bookhoard-reader-style");
    if (!st) {
      st = doc.createElementNS("http://www.w3.org/1999/xhtml", "style");
      st.id = "bookhoard-reader-style";
      (doc.head || doc.documentElement).appendChild(st);
    }
    st.textContent = styleFor();
  };
  const savePos = debounce(() => {
    const doc = frame.contentDocument;
    if (!doc || !doc.scrollingElement) return;
    const se = doc.scrollingElement;
    const ratio = se.scrollHeight > se.clientHeight ? se.scrollTop / (se.scrollHeight - se.clientHeight) : 0;
    try { localStorage.setItem(posKey, JSON.stringify({ href: spine[idx], ratio, at: Date.now(), pct: Math.round(((idx + ratio) / spine.length) * 100) })); } catch (e) {}
    reportProgress(id, (idx + ratio) / spine.length);
    $("#r-bar").style.width = `${Math.round(((idx + ratio) / spine.length) * 100)}%`;
  }, 300);
  const updateChrome = () => {
    $("#r-pos").textContent = `${idx + 1} / ${spine.length}`;
    $("#r-prev").disabled = idx === 0;
    $("#r-next").disabled = idx >= spine.length - 1;
    // the last TOC entry that starts at or before this chapter
    let best = 0;
    toc.forEach((t, i) => { const j = spine.indexOf(t.href.split("#")[0]); if (j !== -1 && j <= idx) best = i; });
    $("#r-toc").value = String(best);
    $("#r-bar").style.width = `${Math.round((idx / spine.length) * 100)}%`;
  };
  let restore = saved.href === spine[idx] ? saved.ratio : 0;
  const go = (i, hash = "", ratio = 0) => {
    idx = Math.min(Math.max(0, i), spine.length - 1);
    restore = ratio;
    frame.src = base + spine[idx].split("/").map(encodeURIComponent).join("/") + hash;
    updateChrome();
  };
  frame.addEventListener("load", () => {
    const doc = frame.contentDocument;
    if (!doc) return;
    // keep idx in sync when the reader follows a link inside the book
    const path = decodeURIComponent((frame.contentWindow.location.pathname || "").slice(base.length));
    const j = spine.indexOf(path);
    if (j !== -1 && j !== idx) { idx = j; updateChrome(); }
    applyStyle();
    if (restore && doc.scrollingElement) {
      const se = doc.scrollingElement;
      setTimeout(() => { se.scrollTop = restore * (se.scrollHeight - se.clientHeight); restore = 0; }, 50);
    }
    doc.addEventListener("scroll", savePos, { passive: true });
    doc.addEventListener("keydown", readerKeys);
    // phones: swipe sideways for the next/previous chapter, tap the middle to hide the bars
    let sx = null, sy = 0, st0 = 0;
    doc.addEventListener("touchstart", (e) => { const p = e.touches[0]; sx = p.clientX; sy = p.clientY; st0 = Date.now(); }, { passive: true });
    doc.addEventListener("touchend", (e) => {
      if (sx === null) return;
      const p = e.changedTouches[0], dx = p.clientX - sx, dy = p.clientY - sy, quick = Date.now() - st0 < 600;
      sx = null;
      if (quick && Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 1.8) { if (dx < 0 && idx < spine.length - 1) go(idx + 1); else if (dx > 0 && idx > 0) go(idx - 1); return; }
      if (quick && Math.abs(dx) < 10 && Math.abs(dy) < 10 && !e.target.closest?.("a")) {
        const w = frame.clientWidth;
        if (p.clientX > w * 0.3 && p.clientX < w * 0.7) $(".reader")?.classList.toggle("immersive");
      }
    }, { passive: true });
    savePos();
  });
  const readerKeys = (e) => {
    if (e.key === "ArrowRight") { e.preventDefault(); if (idx < spine.length - 1) go(idx + 1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); if (idx > 0) go(idx - 1); }
    else if (e.key === "Escape") { closeReader(id); }
  };
  state.readerKeys = readerKeys;
  document.title = info.title;
  $("#r-close").onclick = (e) => { e.preventDefault(); closeReader(id); };
  $("#r-prev").onclick = () => go(idx - 1);
  $("#r-next").onclick = () => go(idx + 1);
  $("#r-toc").onchange = (e) => {
    const t = toc[Number(e.target.value)];
    const [href, frag] = t.href.split("#");
    const j = spine.indexOf(href);
    go(j === -1 ? 0 : j, frag ? "#" + frag : "");
  };
  $("#r-smaller").onclick = () => { prefs.size = Math.max(70, prefs.size - 10); saveReaderPrefs(prefs); applyStyle(); };
  $("#r-bigger").onclick = () => { prefs.size = Math.min(200, prefs.size + 10); saveReaderPrefs(prefs); applyStyle(); };
  $("#r-more").onclick = () => { $("#r-pop").hidden = !$("#r-pop").hidden; };
  const setPref = (k, v) => { prefs[k] = v; saveReaderPrefs(prefs); applyStyle(); };
  $("#r-font").onchange = (e) => setPref("font", e.target.value);
  $("#r-line").onchange = (e) => setPref("line", Number(e.target.value));
  $("#r-width").onchange = (e) => setPref("width", e.target.value);
  $("#r-justify").onchange = (e) => setPref("justify", e.target.checked);
  const setReaderTheme = (t) => {
    prefs.theme = t; saveReaderPrefs(prefs);
    $$("#r-theme button").forEach((b) => b.classList.toggle("active", b.dataset.t === t));
    $("#r-theme-sel").value = t;
    $(".reader").dataset.theme = t; applyStyle();
  };
  $("#r-theme").onclick = (e) => { const t = e.target.closest("button")?.dataset.t; if (t) setReaderTheme(t); };
  $("#r-theme-sel").onchange = (e) => setReaderTheme(e.target.value);
  go(idx, "", restore);
}

/* ───────────────────────── book page ───────────────────────── */
function openBook(id) { location.hash = `#/book/${id}`; }
function closeDrawer() { location.hash = state.lastListHash || "#/library"; }
function isStandalone() {
  return window.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone === true;
}
function readingLine(r) {
  if (!r || (!r.finished && !(r.percentage > 0))) return "";
  const when = new Date((r.finished_at || r.updated_at) * 1000).toLocaleDateString(LANG);
  if (r.finished) return `<div class="reading-line">✓ ${esc(t("Finished {0}", when))}</div>`;
  const pct = Math.round(r.percentage * 100);
  return `<div class="reading-line"><div class="bar"><div style="width:${pct}%"></div></div>${esc(t("{0}% read", pct))} · ${esc(r.device || "")} · ${esc(when)}</div>`;
}
async function saveMine(bookId, json) {
  const r = await api(`/api/reading/marks/${bookId}`, { method: "PUT", json });
  loadMyCounts();
  return r;
}
async function loadMyCounts() {
  try {
    const c = await api("/api/reading/marks");
    $("#my-list").innerHTML = Object.keys(STATUS).map((s) => `<a href="${link("library", { status: s })}" data-my="${s}"><span class="shelf-icon">${STATUS[s][0]}</span>${esc(t(STATUS[s][1]))}<span class="count">${c[s] || ""}</span></a>`).join("")
      + `<a href="${link("library", { stars: "1" })}" data-my="stars"><span class="shelf-icon">★</span>${esc(t("My ratings"))}</a>`;
    markActiveNav();
  } catch (e) { /* ignore */ }
}
async function renderBookPage(id) {
  markActiveNav();
  $("#view").innerHTML = `<div class="loading"><span class="spinner"></span> Loading…</div>`;
  try { renderBook(await api(`/api/books/${id}`)); }
  catch (e) { $("#view").innerHTML = `<div class="empty-state"><h2>Book not found</h2>${esc(e.message)}</div>`; }
}
function renderBook(b) {
  if (state.route !== "book") { location.hash = `#/book/${b.id}`; return; }
  const view = $("#view");
  const metaBadge = { matched: "✓ " + srcLabel(b.lc_url), manual: "edited", nomatch: t("not found"), none: "not matched yet" }[b.meta_status] || "";
  const year = (b.published || "").slice(0, 4);
  const by = (b.authors || []).map((a, i) => `${i === 0 ? '<span class="ava" id="d-ava"></span>' : ""}<a class="link" href="${authorLink(a)}">${esc(an(a))}</a>`).join(", ") || "Unknown author";
  view.innerHTML = `
    <a class="back-link" data-close>‹ Back</a>
    <div class="hero book-page" style="${heroTint(b.cover_color, b.title)}">
      ${b.cover ? `<div class="hero-bg" style="background-image:url('${coverURL(b)}')"></div>` : ""}
      <div class="hero-inner">
        <div class="book3d"><div class="b"><div class="back"></div>${coverHTML(b, false)}<div class="pages"></div></div></div>
        <div class="book-meta">
          ${b.series ? `<div class="kicker"><a class="link" href="${link("library", { series: b.series })}">${esc(b.series)}</a>${b.series_index != null ? ` · Book ${esc(fmtIdx(b.series_index))}` : ""}</div>` : ""}
          <h1>${esc(b.title)}</h1>
          <div class="by">${by}</div>
          <div class="facts">${b.rating ? `<span>${stars(b.rating)}</span>` : ""}${year ? `<span>${esc(year)}</span>` : ""}${b.pages ? `<span>${b.pages} pages</span>` : ""}${b.publisher ? `<span>${esc(b.publisher)}</span>` : ""}${b.language ? `<span>${esc(b.language.toUpperCase())}</span>` : ""}</div>
          <div class="hero-actions">
            ${(b.files || []).some((f) => ["epub", "kepub", "pdf"].includes(f.format)) ? readLink(b.id, "📖 Read") : ""}
            ${(b.files || []).map((f) => `<a class="btn" href="/download/${b.id}/f/${f.id}/${encodeURIComponent(b.title)}${fmtSuffix(f.format)}">⬇ ${esc(f.format.toUpperCase())}</a>`).join("")}
            <button class="btn admin-only" data-act="match" title="${esc(t("Look this book up in: {0}", sourcesText()))}">✦ ${t("Match|metadata")}</button>
            <button class="btn admin-only" data-act="edit">✎ Edit</button>
            <button class="btn admin-only" data-act="cover">🖼 Cover</button>
            <button class="btn admin-only" data-act="delete" title="Delete book" aria-label="Delete book">🗑</button>
          </div>
          <div class="mine-bar">
            <div class="seg" id="my-status" role="group" aria-label="${esc(t("Status"))}">${Object.keys(STATUS).map((s) => `<button type="button" class="${b.mine?.status === s ? "on" : ""}" data-status="${s}">${statusLabel(s)}</button>`).join("")}</div>
            ${starInputHTML(b.mine?.rating)}
          </div>
          ${readingLine(b.reading)}
        </div>
      </div>
    </div>
    <div class="book-body">
      <div>
        <div class="d-block my-note"><h4>${t("My note")} <small class="hint" id="note-state"></small></h4>
          <textarea id="my-note" rows="${b.mine?.note ? 4 : 2}" placeholder="${esc(t("Thoughts, quotes, who recommended it… Only you see it."))}">${esc(b.mine?.note || "")}</textarea></div>
        ${b.description ? `<div class="d-block"><h4>About this book</h4><div class="d-desc ${b.description.length > 700 ? "clamped" : ""}" id="d-desc">${esc(b.description)}</div>
          ${b.description.length > 700 ? `<button class="btn small" id="more-desc" style="margin-top:10px">Read more</button>` : ""}</div>` : ""}
        <div class="d-block"><h4>Tags</h4><div class="chips" id="d-tags">
          ${(b.tags || []).map((t) => `<span class="chip"><a href="${link("library", { tag: t })}">${esc(t)}</a><span class="x" data-untag="${esc(t)}" title="Remove tag">✕</span></span>`).join("")}
          <input id="add-tag" list="tag-options" placeholder="＋ add tag" style="width:130px;padding:3px 12px;border-radius:99px;font-size:12.5px">
          <datalist id="tag-options">${state.tags.map((t) => `<option value="${esc(t.name)}">`).join("")}</datalist>
        </div></div>
        <div class="d-block"><h4>Bookshelves</h4><div class="chips" id="d-shelves">
          ${state.shelves.map((s) => `<button class="chip shelf-toggle ${b.shelves.includes(s.id) ? "active" : ""}" data-shelf-toggle="${s.id}"><span class="shelf-icon">${esc(s.icon || "📚")}</span>${esc(s.name)}</button>`).join("")}
          <button class="chip" data-act="new-shelf">＋ New shelf</button></div></div>
        <div id="d-extra"></div>
      </div>
      <aside class="panel">
        <h4>Details</h4>
        <dl class="kv">
          ${[["Series", seriesLabel(b)], ["Published", b.published], ["Publisher", b.publisher], ["Translator", b.translator], ["Pages", b.pages],
             ["Language", b.language], ["ISBN", b.isbn], ["Sorted as", b.author_sort], ["Metadata", metaBadge],
             ["Added", new Date(b.added_at * 1000).toLocaleDateString()]].filter(([, v]) => v).map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}
          ${b.lc_url ? `<dt>Source</dt><dd><a href="${esc(b.lc_url)}" target="_blank" rel="noopener" style="color:var(--accent)">${srcLabel(b.lc_url)} ↗</a></dd>` : ""}
        </dl>
        <h4 style="margin-top:22px">Files</h4>
        <div class="file-list">${(b.files || []).map((f) => `<div class="file-row">
          <span class="fmt-badge">${esc(f.format.toUpperCase())}</span><span class="m">${fmtSize(f.size)}</span>
          <button class="icon-btn" data-rm-file="${f.id}" title="Remove this format" aria-label="Remove ${esc(f.format)}">✕</button>
          <span class="fp" title="${esc(f.file_path)}">${esc(f.file_path.split("/").pop())}</span></div>`).join("")}</div>
      </aside>
    </div>
    <div id="d-related"></div>`;

  // author avatar + related rows load after the page is visible
  if (b.authors?.length) {
    api("/api/authors/profile?" + new URLSearchParams({ name: b.authors[0] })).then((a) => {
      const el = $("#d-ava");
      if (!el) return;
      el.outerHTML = a.photo ? `<img src="/api/authors/${a.id}/photo" alt="">` : `<span class="ava">${esc(initials(b.authors[0]))}</span>`;
    }).catch(() => $("#d-ava")?.remove());
  } else $("#d-ava")?.remove();
  api(`/api/books/${b.id}/related`).then((r) => {
    const box = $("#d-related");
    if (!box || state.route !== "book") return;
    box.innerHTML = (r.series.length > 1 ? rowSection(b.series, r.series, { idx: true, currentId: b.id, seeAll: link("library", { series: b.series }) }) : "") +
      (r.by_author.length ? rowSection(`More by ${an(b.authors[0])}`, r.by_author, { seeAll: authorLink(b.authors[0]) }) : "");
    const cur = $(".row-scroll .card.current");
    if (cur) { const row = cur.parentElement; row.scrollLeft = cur.offsetLeft - row.offsetLeft - (row.clientWidth - cur.clientWidth) / 2; }
  }).catch(() => {});

  view.onclick = async (e) => {
    const t = e.target;
    if (t.closest("[data-close]")) { e.preventDefault(); return closeDrawer(); }
    const st = t.closest("[data-shelf-toggle]");
    if (st) {
      const sid = Number(st.dataset.shelfToggle);
      const on = st.classList.toggle("active");
      try {
        if (on) await api(`/api/shelves/${sid}/books`, { method: "POST", json: { book_ids: [b.id] } });
        else await api(`/api/shelves/${sid}/books/${b.id}`, { method: "DELETE" });
        b.shelves = on ? [...b.shelves, sid] : b.shelves.filter((x) => x !== sid);
        loadSidebar();
      } catch (err) { toast(err.message, true); }
      return;
    }
    const rf = t.closest("[data-rm-file]");
    if (rf) {
      const f = b.files.find((x) => x.id === Number(rf.dataset.rmFile));
      const last = b.files.length === 1;
      if (await confirmModal(last ? "Delete this book?" : `Remove the ${f.format.toUpperCase()} file?`,
          last ? `This is the only file, so “${b.title}” will be removed from the library.` : `The file is deleted from disk; the book and its other formats stay.`,
          last ? "Delete book" : "Remove file")) {
        const r = await api(`/api/books/${b.id}/files/${f.id}`, { method: "DELETE" });
        if (r.deleted) { toast("Book deleted"); closeDrawer(); }
        else { renderBook(r); toast(t("{0} removed", f.format.toUpperCase())); }
        loadSidebar();
      }
      return;
    }
    const ut = t.closest("[data-untag]");
    if (ut) return saveBook(b.id, { tags: b.tags.filter((x) => x !== ut.dataset.untag) });
    if (t.id === "more-desc") { $("#d-desc").classList.remove("clamped"); t.remove(); return; }
    const act = t.closest("[data-act]")?.dataset.act;
    const stb = t.closest("[data-status]");
    if (stb) {
      const s = stb.dataset.status === b.mine?.status ? "none" : stb.dataset.status;  // clicking the active one clears it
      try {
        const r = await saveMine(b.id, { status: s });
        b.mine = r; b.reading = r.reading;
        renderBook(b);
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (act === "edit") return editBook(b);
    if (act === "cover" || t.closest(".book3d")) return coverDialog(b);
    if (act === "match") return matchBook(b);
    if (act === "new-shelf") return editShelf(null, b.id);
    if (act === "delete") {
      if (await confirmModal("Delete this book?", `“${b.title}” and all its files will be removed from the library.`, "Delete")) {
        await api(`/api/books/${b.id}`, { method: "DELETE" });
        toast("Book deleted"); loadSidebar(); closeDrawer();
      }
    }
  };
  wireStars($("#my-stars"), async (v) => {
    try { b.mine = await saveMine(b.id, { rating: v }); } catch (err) { toast(err.message, true); }
  });
  const note = $("#my-note");
  let noteTimer = null;
  const saveNote = async () => {
    clearTimeout(noteTimer);
    const v = note.value.trim();
    if (v === (b.mine?.note || "")) return;
    $("#note-state").textContent = t("Saving…");
    try { b.mine = await saveMine(b.id, { note: v }); $("#note-state").textContent = "✓ " + t("Saved"); }
    catch (err) { $("#note-state").textContent = ""; toast(err.message, true); }
  };
  note.addEventListener("input", () => { clearTimeout(noteTimer); noteTimer = setTimeout(saveNote, 1200); note.rows = Math.max(note.rows, Math.min(14, note.value.split("\n").length + 1)); });
  note.addEventListener("blur", saveNote);
  $("#add-tag").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.value.trim()) {
      const v = e.target.value.trim();
      if (!b.tags.includes(v)) saveBook(b.id, { tags: [...b.tags, v] });
    }
  });
  $("#add-tag").addEventListener("change", (e) => {
    const v = e.target.value.trim();
    if (v && state.tags.some((t) => t.name === v) && !b.tags.includes(v)) saveBook(b.id, { tags: [...b.tags, v] });
  });
}
/* cover editor */
async function coverDialog(b) {
  const dlg = $("#modal"), body = $("#modal-body");
  body.onsubmit = (e) => e.preventDefault(); body.onkeydown = null; body.dataset.view = "cover";
  const hasFile = (b.files || []).some((f) => ["epub", "kepub", "fb2", "cbz"].includes(f.format));
  const hasEpub = (b.files || []).some((f) => ["epub", "kepub"].includes(f.format));
  body.innerHTML = `<h2>Cover</h2>
    <div class="cover-edit">
      <div class="cover-now">${coverHTML(b, false)}</div>
      <div class="cover-src">
        <label class="drop" id="cv-drop"><input type="file" accept="image/*" id="cv-file" hidden>
          <b>Upload an image</b><span>Click to choose, or drop an image here</span></label>
        <div class="cv-url"><input id="cv-url" placeholder="…or paste an image address (https://…)"><button type="button" class="btn" id="cv-url-go">Use</button></div>
        <div class="cv-row">
          ${hasFile ? `<button type="button" class="btn small" id="cv-fromfile">From the book file</button>` : ""}
          ${hasEpub && b.cover ? `<button type="button" class="btn small" id="cv-embed-now" title="${esc(t("Write the cover shown here into the EPUB/KEPUB file"))}">${t("Put this cover into the file")}</button>` : ""}
          ${b.cover ? `<button type="button" class="btn small danger" id="cv-remove">Remove cover</button>` : ""}
        </div>
        ${hasEpub ? `<label class="block-tags cv-embed"><input type="checkbox" id="cv-embed" ${state.stats.write_cover_to_files ? "checked" : ""}> ${t("Also save the new cover in the e-book file (EPUB/KEPUB)")}</label>` : ""}
      </div>
    </div>
    <div class="field-label">${t("Covers from {0}", [...new Set([...metaSources().filter((s) => s === "lubimyczytac" || s === "hardcover").map((s) => SOURCE_LABELS[s]), "Google Books", "Open Library"])].join(", "))} <span class="hint">${t("— the size shows how sharp each one is")}</span></div>
    <div id="cv-q" class="cv-url"><input id="cv-q-input" value="${esc([b.title, (b.authors || [])[0]].filter(Boolean).join(" "))}"><button type="button" class="btn" id="cv-q-go">Search</button></div>
    <div class="cv-grid" id="cv-grid"><div class="loading"><span class="spinner"></span> Looking for covers…</div></div>
    <div class="modal-actions"><button type="button" class="btn" data-x>Close</button></div>`;
  if (!dlg.open) dlg.showModal();
  const done = (nb, msg) => {
    toast(msg);
    if (nb.embed && nb.embed.kept) toast(t("The e-book file already had a sharper cover, so it was kept there ({0})", nb.embed.kept));
    dlg.close(); renderBook(nb); loadSidebar();
  };
  const busy = (el) => { el.dataset.label = el.innerHTML; el.innerHTML = `<span class="spinner"></span>`; el.disabled = true; };
  const unbusy = (el) => { el.innerHTML = el.dataset.label; el.disabled = false; };
  $("[data-x]", body).onclick = () => dlg.close();
  const embed = () => ($("#cv-embed", body) ? $("#cv-embed", body).checked : false);
  const savedMsg = (msg) => (embed() ? `${t(msg)} · ${t("also in the e-book file")}` : msg);
  $("#cv-embed-now", body)?.addEventListener("click", async (e) => {
    busy(e.target);
    try { const r = await api(`/api/books/${b.id}/cover/embed`, { method: "POST" }); toast(t("Cover saved in {0} file(s)", r.files)); unbusy(e.target); }
    catch (err) { toast(err.message, true); unbusy(e.target); }
  });
  const upload = async (file) => {
    if (!file) return;
    const fd = new FormData(); fd.append("file", file); fd.append("embed", embed() ? "1" : "0");
    try { done(await api(`/api/books/${b.id}/cover`, { method: "POST", body: fd }), savedMsg("Cover updated")); }
    catch (e) { toast(e.message, true); }
  };
  $("#cv-file", body).onchange = (e) => upload(e.target.files[0]);
  const drop = $("#cv-drop", body);
  drop.addEventListener("dragover", (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); e.stopPropagation(); drop.classList.remove("over"); upload(e.dataTransfer.files[0]); });
  $("#cv-url-go", body).onclick = async (e) => {
    const url = $("#cv-url", body).value.trim(); if (!url) return;
    busy(e.target);
    try { done(await api(`/api/books/${b.id}/cover`, { method: "POST", json: { url, embed: embed() } }), savedMsg("Cover updated")); }
    catch (err) { toast(err.message, true); unbusy(e.target); }
  };
  $("#cv-fromfile", body)?.addEventListener("click", async (e) => {
    busy(e.target);
    try { done(await api(`/api/books/${b.id}/cover`, { method: "POST", json: { from_file: true } }), "Cover taken from the book file"); }
    catch (err) { toast(err.message, true); unbusy(e.target); }
  });
  $("#cv-remove", body)?.addEventListener("click", async () => {
    done(await api(`/api/books/${b.id}/cover`, { method: "DELETE" }), "Cover removed");
  });
  const search = async (q) => {
    const grid = $("#cv-grid", body);
    grid.innerHTML = `<div class="loading"><span class="spinner"></span> Looking for covers…</div>`;
    let list;
    try { list = await api(`/api/books/${b.id}/cover/candidates?` + new URLSearchParams({ q: q || "" })); }
    catch (e) { grid.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
    if (!list.length) { grid.innerHTML = `<p class="hint">No covers found — try a shorter title.</p>`; return; }
    grid.innerHTML = list.map((c, i) => `<button type="button" class="cv-cand" data-i="${i}" title="${esc(c.title)} — ${esc((c.authors || []).join(", "))}${c.year ? " (" + esc(c.year) + ")" : ""}">
      <span class="cv-img"><img src="${esc(c.cover_url)}" referrerpolicy="no-referrer" alt="" loading="lazy"><em class="cv-size"></em></span>
      <span class="cv-src cv-${esc(c.source || "lubimyczytac")}">${esc(c.label || "lubimyczytac")}</span><span>${esc(c.title)}</span></button>`).join("");
    // show each image's real size; hide the ones that turn out to be empty placeholders
    $$(".cv-cand img", grid).forEach((img) => {
      const mark = () => {
        const w = img.naturalWidth, h = img.naturalHeight, cand = img.closest(".cv-cand");
        if (!w || w < 60 || h < 60) { cand.remove(); return; }
        const em = cand.querySelector(".cv-size");
        em.textContent = `${w}×${h}`;
        em.className = "cv-size " + (h >= 1000 ? "hi" : h >= 600 ? "mid" : "lo");
        cand.dataset.px = String(w * h);
      };
      img.complete && img.naturalWidth ? mark() : img.addEventListener("load", mark);
      img.addEventListener("error", () => img.closest(".cv-cand")?.remove());
    });
    $$(".cv-cand", grid).forEach((btn) => btn.onclick = async () => {
      const c = list[Number(btn.dataset.i)];
      btn.classList.add("busy");
      const payload = c.source === "lubimyczytac" || !c.source ? { lc_url: c.url, url: c.cover_url, embed: embed() }
        : c.source === "shelfmark" ? { shelfmark_cover: c.cover_url, embed: embed() } : { url: c.cover_url, embed: embed() };
      try { done(await api(`/api/books/${b.id}/cover`, { method: "POST", json: payload }), savedMsg(c.source === "google" ? "Cover from Google Books" : c.source === "openlibrary" ? "Cover from Open Library" : c.source === "shelfmark" ? "Cover from Anna's Archive" : c.source === "eisbn" ? "Cover from e-ISBN (Biblioteka Narodowa)" : c.source === "hardcover" ? "Cover from Hardcover" : "Cover from lubimyczytac")); }
      catch (e) { toast(e.message, true); btn.classList.remove("busy"); }
    });
  };
  $("#cv-q-go", body).onclick = () => search($("#cv-q-input", body).value);
  $("#cv-q-input", body).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); search(e.target.value); } };
  $("#cv-url", body).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#cv-url-go", body).click(); } };
  search("");
}
async function saveBook(id, patch, msg) {
  try {
    const b = await api(`/api/books/${id}`, { method: "PATCH", json: patch });
    renderBook(b);
    if (msg) toast(msg);
    loadSidebar();
  } catch (e) { toast(e.message, true); }
}
function refreshCard(b) {
  $$(`[data-book="${b.id}"]`).forEach((el) => { if (el.closest("#books")) el.outerHTML = (state.view === "grid" ? cardHTML : rowHTML)(b); });
}


/* ───────────────────────── suggestions dropdown (edit form) ───────────────────────── */
const _facetCache = {};
function facetList(kind) {
  _facetCache[kind] ??= api(`/api/facets/${kind}`).catch(() => []);
  return _facetCache[kind];
}
function foldPl(x) { return (x || "").toLocaleLowerCase("pl").normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ł/g, "l"); }
/* attachSuggest(input, kind, sep): sep "," or "&" for lists, null for a single value */
function attachSuggest(input, kind, sep = null) {
  const wrap = document.createElement("div");
  wrap.className = "suggest";
  input.replaceWith(wrap);
  wrap.append(input);
  const pop = document.createElement("div");
  pop.className = "suggest-pop";
  pop.hidden = true;
  wrap.append(pop);
  input.setAttribute("autocomplete", "off");
  let items = [], active = -1;
  const parts = () => (sep ? input.value.split(sep) : [input.value]);
  const joiner = sep === "&" ? " & " : sep ? ", " : "";
  // tidy up a dangling separator when leaving the field
  input.addEventListener("blur", () => {
    if (!sep) return;
    const v = input.value.split(sep).map((p) => p.trim()).filter(Boolean).join(joiner);
    if (v !== input.value) { input.value = v; input.dispatchEvent(new Event("change", { bubbles: true })); }
  });
  const current = () => parts().at(-1).trim();
  const show = async () => {
    const all = await facetList(kind);
    const q = foldPl(current());
    const taken = new Set(parts().slice(0, -1).map((x) => x.trim().toLocaleLowerCase("pl")));
    let list = all.filter((x) => !taken.has(x.name.toLocaleLowerCase("pl")) && x.name.toLocaleLowerCase("pl") !== current().toLocaleLowerCase("pl"));
    if (q) {
      list = list.filter((x) => foldPl(x.name).includes(q))
        .sort((a, b) => (foldPl(b.name).startsWith(q) - foldPl(a.name).startsWith(q)) || b.count - a.count);
    } else list = [...list].sort((a, b) => b.count - a.count);
    items = list.slice(0, 8);
    active = -1;
    if (!items.length || document.activeElement !== input) { pop.hidden = true; return; }
    pop.innerHTML = `${q ? "" : `<div class="suggest-h">${t("In your library")}</div>`}` + items.map((x, i) => {
      const n = foldPl(x.name), j = q ? n.indexOf(q) : -1;
      const label = j >= 0 ? `${esc(x.name.slice(0, j))}<b>${esc(x.name.slice(j, j + q.length))}</b>${esc(x.name.slice(j + q.length))}` : esc(x.name);
      return `<button type="button" class="suggest-item" data-i="${i}"><span>${label}</span><small>${x.count}</small></button>`;
    }).join("");
    pop.hidden = false;
  };
  const pick = (i) => {
    const x = items[i]; if (!x) return;
    if (sep) {
      const ps = parts(); ps[ps.length - 1] = x.name;
      input.value = ps.map((p) => p.trim()).filter(Boolean).join(joiner) + joiner;
    } else input.value = x.name;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    if (!sep) { pop.hidden = true; }
    input.focus();
  };
  const mark = () => $$(".suggest-item", pop).forEach((b, i) => b.classList.toggle("active", i === active));
  input.addEventListener("input", show);
  input.addEventListener("focus", show);
  input.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== input) pop.hidden = true; }, 150));
  input.addEventListener("keydown", (e) => {
    if (pop.hidden) return;
    if (e.key === "ArrowDown") { e.preventDefault(); active = (active + 1) % items.length; mark(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); active = (active - 1 + items.length) % items.length; mark(); }
    else if ((e.key === "Enter" || e.key === "Tab") && active >= 0) { e.preventDefault(); pick(active); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); pop.hidden = true; }
  });
  pop.addEventListener("mousedown", (e) => e.preventDefault()); // keep focus in the input
  pop.addEventListener("click", (e) => { const b = e.target.closest(".suggest-item"); if (b) pick(Number(b.dataset.i)); });
}

function editBook(b) {
  const box = $("#d-extra");
  box.innerHTML = `<div class="d-block"><h4>Edit metadata</h4><form class="form" id="edit-form">
    <label class="full">Title<input name="title" value="${esc(b.title)}" required></label>
    <label class="full">Authors <small>(separate with &amp;)</small><input name="authors" value="${esc((b.authors || []).join(" & "))}"></label>
    <label class="full">Sort authors as <small>(Surname, First name — filled in automatically; fix it for names it gets wrong)</small><input name="author_sort" value="${esc(b.author_sort || "")}" placeholder="Sapkowski, Andrzej"></label>
    <label>Series<input name="series" value="${esc(b.series || "")}"></label>
    <label>Number in series<input name="series_index" type="number" step="0.1" value="${b.series_index ?? ""}"></label>
    <label class="full">Tags <small>(comma separated)</small><input name="tags" value="${esc((b.tags || []).join(", "))}"></label>
    <label>Publisher<input name="publisher" value="${esc(b.publisher || "")}"></label>
    <label>Published<input name="published" value="${esc(b.published || "")}" placeholder="YYYY or YYYY-MM-DD"></label>
    <label>Language<input name="language" value="${esc(b.language || "")}" placeholder="pl"></label>
    <label>ISBN<input name="isbn" value="${esc(b.isbn || "")}"></label>
    <label>Translator<input name="translator" value="${esc(b.translator || "")}"></label>
    <label>Rating (0–10)<input name="rating" type="number" step="0.1" min="0" max="10" value="${b.rating ?? ""}"></label>
    <label class="full">Description<textarea name="description">${esc(b.description || "")}</textarea></label>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end;grid-column:1/-1">
      <button type="button" class="btn" id="cancel-edit">Cancel</button><button class="btn primary">Save</button></div>
  </form></div>`;
  box.scrollIntoView({ behavior: "smooth" });
  $("#cancel-edit").onclick = () => (box.innerHTML = "");
  const f = $("#edit-form");
  for (const k of Object.keys(_facetCache)) delete _facetCache[k];  // fresh lists for each edit
  attachSuggest(f.authors, "authors", "&");
  attachSuggest(f.series, "series");
  attachSuggest(f.tags, "tags", ",");
  attachSuggest(f.publisher, "publisher");
  attachSuggest(f.translator, "translator");
  attachSuggest(f.language, "language");
  // a new author: fill in "Sort authors as" for them
  f.authors.addEventListener("change", () => {
    if (f.author_sort.dataset.touched) return;
    f.author_sort.value = f.authors.value.split("&").map((x) => x.trim()).filter(Boolean).map(surnameFirst).join(" & ");
  });
  f.author_sort.addEventListener("input", () => (f.author_sort.dataset.touched = "1"));
  $("#edit-form").onsubmit = (e) => {
    e.preventDefault();
    saveBook(b.id, Object.fromEntries(new FormData(e.target)), "Saved");
  };
}

/* lubimyczytac matching */
async function matchBook(b, query) {
  const box = $("#d-extra");
  const srcs = metaSources();
  const only = state.matchSource && srcs.includes(state.matchSource) ? state.matchSource : "";
  box.innerHTML = `<div class="d-block"><h4>${t("Match")} <small class="hint">${esc(only ? SOURCE_LABELS[only] : sourcesText())}</small></h4>
    <form id="lc-q" style="display:flex;gap:8px;margin-bottom:10px"><input name="q" style="flex:1" value="${esc(query || [b.title, (b.authors || [])[0]].filter(Boolean).join(" "))}"><button class="btn">Search</button></form>
    ${srcs.length > 1 ? `<div class="chips src-pick" style="margin-bottom:12px">${["", ...srcs].map((s) => `<button type="button" class="chip ${s === only ? "active" : ""}" data-src="${s}">${esc(s ? SOURCE_LABELS[s] : t("All sources"))}</button>`).join("")}</div>` : ""}
    <div id="lc-results"><div class="loading"><span class="spinner"></span> ${t("Searching {0}…", esc(only ? SOURCE_LABELS[only] : sourcesText()))}</div></div></div>`;
  $$(".src-pick [data-src]", box).forEach((x) => x.onclick = () => { state.matchSource = x.dataset.src; matchBook(b, $("#lc-q").q.value); });
  box.scrollIntoView({ behavior: "smooth" });
  $("#lc-q").onsubmit = (e) => { e.preventDefault(); matchBook(b, e.target.q.value); };
  let list;
  try { list = await api(`/api/books/${b.id}/lc/candidates?` + new URLSearchParams({ q: query || "", source: only })); }
  catch (e) { $("#lc-results").innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  if (!list.length) { $("#lc-results").innerHTML = `<p style="color:var(--muted)">No results. Try a shorter title or the ISBN.</p>`; return; }
  $("#lc-results").innerHTML = `<div class="match-list">${list.map((c, i) => `
    <div class="match" data-i="${i}">${c.cover_url ? `<img src="${esc(c.cover_url)}" alt="" referrerpolicy="no-referrer">` : `<div class="ph"></div>`}
      <div><div style="font-weight:600">${esc(c.title)}${c.title_match && c.title_match !== c.title ? ` <span style="color:var(--muted);font-weight:500">(${esc(c.title_match)})</span>` : ""}</div><div style="color:var(--muted);font-size:13px">${srcs.length > 1 ? `<span class="src-badge src-${esc(c.source)}">${esc(c.source_label || SOURCE_LABELS[c.source] || "")}</span> ` : ""}${esc(c.authors.join(", "))}${c.series ? " · " + esc(c.series) : ""}${c.year ? " · " + esc(c.year) : ""}${c.rating ? " · ★ " + c.rating : ""}</div></div>
      <span class="match-acts"><span class="score ${c.score >= 0.8 ? "hi" : ""}">${Math.round(c.score * 100)}%</span>
        <button type="button" class="btn small primary" data-quick="basic" data-i="${i}" title="${esc(t("Replace the title, authors, series and tags with the ones from this edition"))}">✓ ${t("Match")}</button></span></div>`).join("")}</div><div id="lc-preview"></div>`;
  $$("[data-quick]", box).forEach((btn) => btn.onclick = (e) => { e.stopPropagation(); quickMatch(b, list[Number(btn.dataset.i)], btn.dataset.quick, btn); });
  $$(".match", box).forEach((m) => m.onclick = () => {
    $$(".match", box).forEach((x) => x.classList.remove("active"));
    m.classList.add("active");
    previewMatch(b, list[Number(m.dataset.i)]);
  });
}
/* one click: take the title, authors, series and tags of a found edition (no field-by-field preview) */
async function quickMatch(b, cand, mode, btn) {
  const label = btn.innerHTML;
  btn.innerHTML = `<span class="spinner"></span>`; btn.disabled = true;
  try {
    const m = await api("/api/lc/book?" + new URLSearchParams({ url: cand.url }));
    const fields = ["title", "authors", "series"].filter((k) => Array.isArray(m[k]) ? m[k].length : m[k]);
    fields.push("tags"); // tags are always replaced – old ones go even if this edition has none
    if (!m.title && !(m.authors || []).length && !(m.tags || []).length) { toast(t("Nothing to take from this edition"), true); btn.innerHTML = label; btn.disabled = false; return; }
    const nb = await api(`/api/books/${b.id}/lc/apply`, { method: "POST", json: { url: cand.url, meta: m, fields } });
    renderBook(nb); refreshCard(nb); loadSidebar();
    toast(t("Matched: {0} — {1} · tags: {2}", nb.title, authorsText(nb.authors, "—"), (nb.tags || []).join(", ") || "—")
      + (nb.series ? ` · ${seriesLabel(nb)}` : ""));
  } catch (e) { toast(e.message, true); btn.innerHTML = label; btn.disabled = false; }
}
async function previewMatch(b, cand) {
  const box = $("#lc-preview");
  box.innerHTML = `<div class="loading"><span class="spinner"></span> Fetching details…</div>`;
  let m;
  try { m = await api("/api/lc/book?" + new URLSearchParams({ url: cand.url })); } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const fields = [
    ["title", "Title", b.title, m.title], ["authors", "Authors", (b.authors || []).join(", "), (m.authors || []).join(", ")],
    ["series", "Series", seriesLabel(b), m.series ? `${m.series}${m.series_index != null ? " #" + m.series_index : ""}` : ""],
    ["description", "Description", b.description, m.description], ["tags", "Tags", (b.tags || []).join(", "), (m.tags || []).join(", ")],
    ["rating", "Rating", b.rating, m.rating], ["publisher", "Publisher", b.publisher, m.publisher],
    ["published", "Published", b.published, m.published], ["isbn", "ISBN", b.isbn, m.isbn], ["pages", "Pages", b.pages, m.pages],
    ["translator", "Translator", b.translator, m.translator], ["language", "Language", b.language, m.language],
    ["cover", "Cover", b.cover ? "current" : "none", m.cover_url ? "new cover" : ""],
  ].filter(([k, , ov, nv]) => (k === "tags" && ov) || (nv !== null && nv !== undefined && nv !== ""));
  box.innerHTML = `<div class="compare"><span></span><span class="h">Field</span><span class="h">New</span><span class="h old-h" style="text-transform:uppercase">Current</span>
    ${fields.map(([k, label, ov, nv]) => `<input type="checkbox" data-field="${k}" ${k === "series" && !nv ? "" : "checked"}><span>${label}</span>
      <span class="val ${k === "tags" ? "tags-val" : ""}">${k === "cover" && m.cover_url ? `<img src="${esc(m.cover_url)}" referrerpolicy="no-referrer" style="height:70px;border-radius:3px">`
        : k === "tags" && !(m.tags || []).length ? `<i style="color:var(--ink-3)">${t("none – current tags will be removed")}</i>`
        : k === "tags" ? `<span class="tag-pick">${(m.tags || []).map((tg) => `<button type="button" class="chip pickable" data-tag="${esc(tg)}" title="${esc(t("Click to leave this tag out"))}">${esc(tg)}</button>`).join(" ")}</span>
          <label class="block-tags"><input type="checkbox" id="lc-block"> ${t("Never add the crossed-out tags again")}</label>`
        : esc(nv)}</span><span class="old val">${esc(ov ?? "")}</span>`).join("")}
  </div><div style="display:flex;justify-content:flex-end;gap:8px"><a class="btn" href="${esc(cand.url)}" target="_blank" rel="noopener">Open ↗</a><button class="btn primary" id="apply-lc">Apply selected</button></div>`;
  $$(".tag-pick .pickable", box).forEach((c) => c.onclick = () => c.classList.toggle("excluded"));
  $("#apply-lc").onclick = async () => {
    const chosen = $$("[data-field]", box).filter((x) => x.checked).map((x) => x.dataset.field);
    const crossed = $$(".tag-pick .excluded", box).map((c) => c.dataset.tag);
    const meta = { ...m, tags: (m.tags || []).filter((tg) => !crossed.includes(tg)) };
    const block = crossed.length && $("#lc-block")?.checked ? crossed : [];
    if (chosen.includes("series")) chosen.push("series_index");
    $("#apply-lc").innerHTML = `<span class="spinner"></span>`;
    try {
      const nb = await api(`/api/books/${b.id}/lc/apply`, { method: "POST", json: { url: cand.url, meta, fields: chosen, block } });
      renderBook(nb); refreshCard(nb); loadSidebar(); toast(t("Metadata applied from {0}", srcLabel(cand.url)));
    } catch (e) { toast(e.message, true); }
  };
}
async function matchAll() {
  const r = await api("/api/lc/match-all", { method: "POST" });
  toast(t("Matching {0} books in the background — refresh in a few minutes", r.queued));
}

/* ───────────────────────── tags manager ───────────────────────── */
function capFirst(x) { x = x || ""; return x.charAt(0).toLocaleUpperCase("pl") + x.slice(1); }
async function manageTags() {
  const [tags, nonGenres] = await Promise.all([api("/api/facets/tags"), api("/api/tags/non-genres")]);
  formModal(`<h2>Tags</h2>
    ${nonGenres.length ? `<div class="notice" style="margin:0"><b>${plural(nonGenres.length, "tag")} aren't genres</b> — usually readers' labels from lubimyczytac or tags a Calibre plugin wrote into the files
      (names of characters, places, “śledztwo”…). Untick any you want to keep, then remove the rest.
      <div class="sync-list small" style="margin-top:10px;max-height:30vh;background:var(--surface);border-radius:10px">
        <label style="display:flex;gap:8px;font-weight:600"><input type="checkbox" id="ng-all" checked> all</label>
        ${nonGenres.map((t) => `<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" data-ng="${esc(t.name)}" checked>${esc(t.name)} <small>${t.count}</small></label>`).join("")}
      </div>
      <button type="button" class="btn primary small" id="ng-remove" style="margin-top:10px">Remove selected tags</button></div>` : ""}
    <p>Click a tag to edit its name — fix typos, capital letters, or type an existing tag to merge them. 🗑 removes it from all books.</p>
    <button type="button" class="btn" id="tags-sync-shortcut">⟳ ${t("Refresh tags and covers…")}</button>
    ${tags.some((tg) => tg.name !== capFirst(tg.name)) ? `<button type="button" class="btn small" id="tags-cap">Aa ${t("Capitalise all tags")}</button>` : ""}
    <div class="tag-admin">${tags.length ? tags.map((tg) => `<div><input class="tag-edit notranslate" value="${esc(tg.name)}" data-old="${esc(tg.name)}" aria-label="${esc(t("Tag name"))}" spellcheck="false"><small>${tg.count}</small>
      ${tg.name !== capFirst(tg.name) ? `<button type="button" class="icon-btn" data-cap="${esc(tg.name)}" title="${esc(t("Capitalise"))}">Aa</button>` : `<i class="cap-sp"></i>`}
      <button type="button" class="icon-btn" data-deltag="${esc(tg.name)}" title="${esc(t("Remove from all books"))}">🗑</button></div>`).join("") : `<div><span style="color:var(--muted)">No tags yet</span></div>`}</div>
    <div class="modal-actions"><button value="cancel" class="btn">Close</button></div>`,
  (body) => {
    $("#tags-sync-shortcut", body).onclick = () => tagSyncDialog(null);
    $("#ng-all", body)?.addEventListener("change", (e) => $$("[data-ng]", body).forEach((c) => (c.checked = e.target.checked)));
    $("#ng-remove", body)?.addEventListener("click", async () => {
      const names = $$("[data-ng]", body).filter((c) => c.checked).map((c) => c.dataset.ng);
      if (!names.length) return toast("Nothing selected", true);
      const r = await api("/api/tags/remove", { method: "POST", json: { names } });
      toast(t("Removed {0} from the library", t(plural(r.removed, "tag"))));
      $("#modal").close(); await loadSidebar(); router(); manageTags();
    });
    const renameTag = async (old, nv) => {
      nv = (nv || "").trim();
      if (nv === old) return;
      try {
        const r = await api("/api/tags/rename", { method: "POST", json: { old, new: nv } });
        toast(nv ? t("Tag renamed: {0} → {1} ({2})", old, nv, t(plural(r.changed, "book"))) : t("Removed {0} from the library", t(plural(1, "tag"))));
      } catch (e) { toast(e.message, true); return; }
      await loadSidebar(); if (state.route === "library" || state.route === "shelf") renderLibrary();
      $("#modal").close(); manageTags();
    };
    $$(".tag-edit", body).forEach((inp) => {
      inp.onkeydown = (e) => {
        if (e.key === "Enter") { e.preventDefault(); inp.blur(); }
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); inp.value = inp.dataset.old; inp.blur(); }
      };
      inp.onchange = () => {
        if (!inp.value.trim()) { inp.value = inp.dataset.old; return; }  // deleting goes through 🗑
        renameTag(inp.dataset.old, inp.value);
      };
    });
    $$("[data-cap]", body).forEach((b) => b.onclick = () => renameTag(b.dataset.cap, capFirst(b.dataset.cap)));
    $$("[data-deltag]", body).forEach((b) => b.onclick = async () => {
      if (await confirmModal(t("Remove tag?"), t("“{0}” will be removed from every book.", b.dataset.deltag), t("Remove"))) renameTag(b.dataset.deltag, "");
      else manageTags();
    });
    $("#tags-cap", body)?.addEventListener("click", async () => {
      const r = await api("/api/tags/capitalize", { method: "POST" });
      toast(t("Capitalised: {0}", r.renamed));
      await loadSidebar(); if (state.route === "library" || state.route === "shelf") renderLibrary();
      $("#modal").close(); manageTags();
    });
  });
}

/* ───────────────────────── refresh tags from lubimyczytac ───────────────────────── */
let syncTimer = null;
function tagSyncDialog(bookIds) {
  const dlg = $("#modal"), body = $("#modal-body");
  const scope = bookIds ? `the ${bookIds.length} selected book${bookIds.length === 1 ? "" : "s"}` : `all ${state.stats.books} books`;
  body.onsubmit = (e) => e.preventDefault();
  body.onkeydown = null;
  body.innerHTML = `<h2>${t("Refresh metadata")}</h2>
    <p class="hint" style="margin-top:-4px">${esc(t("Sources: {0}", sourcesText()))}</p>
    <p>Look up ${scope} on lubimyczytac.pl and update:</p>
    <div class="opt-group">
      <label class="opt"><input type="checkbox" name="tags" checked><span><b>Tags</b> — categories from lubimyczytac</span></label>
      <label class="opt"><input type="checkbox" name="covers"><span><b>Covers</b> — replace covers with the ones from lubimyczytac</span></label>
    </div>
    <div class="field-label">Tags</div>
    <div class="opt-group">
      <label class="opt"><input type="radio" name="mode" value="replace" checked><span><b>Replace</b> — tags become exactly what lubimyczytac has</span></label>
      <label class="opt"><input type="radio" name="mode" value="merge"><span><b>Add</b> — keep my tags, add the ones lubimyczytac has that I don't</span></label>
    </div>
    <label class="opt"><input type="checkbox" name="review" checked><span><b>Let me review</b> the changes before anything is saved</span></label>
    <label class="opt"><input type="checkbox" name="match" checked><span>Also look up books that were never matched (takes longer)</span></label>
    <p class="hint">lubimyczytac is queried politely — roughly ${Math.max(1, Math.round((bookIds ? bookIds.length : state.stats.books) * 1.5 / 60))} min. It runs in the background; you can close this window.</p>
    <div class="modal-actions"><button type="button" class="btn" data-x>Cancel</button><button type="button" class="btn primary" data-go>Start</button></div>`;
  $("[data-x]", body).onclick = () => dlg.close();
  $("[data-go]", body).onclick = async () => {
    const f = new FormData(body);
    try {
      if (!f.get("tags") && !f.get("covers")) return toast("Choose tags and/or covers", true);
      await api("/api/tags/sync", { method: "POST", json: { mode: f.get("mode"), review: !!f.get("review"), match_unmatched: !!f.get("match"),
        tags: !!f.get("tags"), covers: !!f.get("covers"), book_ids: bookIds || null } });
      clearSelection();
      watchTagSync(true);
    } catch (e) { toast(e.message, true); }
  };
  if (!dlg.open) dlg.showModal();
}
async function watchTagSync(showDialog) {
  clearTimeout(syncTimer);
  let st;
  try { st = await api("/api/tags/sync"); } catch (e) { return; }
  $("#sync-tags").classList.toggle("spinning", !!st.running);
  const dlg = $("#modal"), body = $("#modal-body");
  const mine = dlg.open && body.dataset.view === "tagsync";
  if (showDialog || mine) renderTagSync(st);
  if (st.running) syncTimer = setTimeout(() => watchTagSync(false), 1500);
  else if (st.finished && sessionStorage.getItem("bh-sync-notified") !== String(st.finished)) {
    sessionStorage.setItem("bh-sync-notified", String(st.finished));
    if (!mine && !showDialog) toast(t("lubimyczytac refresh finished — books to update: {0}", st.changed));
    loadSidebar();
  }
}
/* review: new tags can be crossed out, removed ones can be kept */
function tagDiffPick(r) {
  const oldT = r.old || [], newT = r.new || [];
  const o = new Set(oldT.map((x) => x.toLowerCase())), n = new Set(newT.map((x) => x.toLowerCase()));
  return [...oldT.filter((x) => !n.has(x.toLowerCase())).map((x) => `<button type="button" class="chip removed pickable" data-kind="old" data-tag="${esc(x)}" title="${esc(t("Click to keep this tag"))}">${esc(x)}</button>`),
          ...newT.map((x) => `<button type="button" class="chip ${o.has(x.toLowerCase()) ? "" : "added"} pickable" data-kind="new" data-tag="${esc(x)}" title="${esc(t("Click to leave this tag out"))}">${esc(x)}</button>`)].join(" ");
}
function tagDiff(oldT, newT) {
  const o = new Set(oldT.map((t) => t.toLowerCase())), n = new Set(newT.map((t) => t.toLowerCase()));
  return [...oldT.filter((t) => !n.has(t.toLowerCase())).map((t) => `<span class="chip removed">${esc(t)}</span>`),
          ...newT.map((t) => `<span class="chip ${o.has(t.toLowerCase()) ? "" : "added"}">${esc(t)}</span>`)].join(" ");
}
function renderTagSync(st) {
  const dlg = $("#modal"), body = $("#modal-body");
  body.dataset.view = "tagsync";
  body.onsubmit = (e) => e.preventDefault();
  const pct = st.total ? Math.round((st.done / st.total) * 100) : 0;
  const counts = `<div class="sync-counts"><span><b>${st.changed}</b> to change</span><span><b>${st.unchanged}</b> already fine</span>
    <span><b>${st.nomatch}</b> not found</span>${st.tags !== false ? `<span><b>${st.notags}</b> no tags there</span>` : ""}${st.errors ? `<span class="err"><b>${st.errors}</b> errors</span>` : ""}</div>`;
  if (st.running) {
    body.innerHTML = `<h2>Refreshing from lubimyczytac…</h2><p>${st.done} of ${st.total} books checked (${st.mode === "replace" ? "replace" : "add"} mode).</p>
      <div class="progress"><div style="width:${pct}%"></div></div>${counts}
      <p class="hint">You can close this window — it keeps going. The ⟳ next to Tags spins while it runs.</p>
      <div class="modal-actions"><button type="button" class="btn danger" data-stop>Stop</button><button type="button" class="btn" data-x>Close</button></div>`;
    $("[data-stop]", body).onclick = () => api("/api/tags/sync/cancel", { method: "POST" });
  } else {
    const changes = st.results.filter((r) => r.status === "changed");
    const missing = st.results.filter((r) => r.status === "nomatch" || r.status === "errors");
    const pending = st.review && changes.some((r) => !r.applied);
    const addedCount = new Map();
    for (const r of changes) {
      if (r.applied) continue;
      const o = new Set((r.old || []).map((x) => x.toLowerCase()));
      for (const x of r.new || []) if (!o.has(x.toLowerCase())) addedCount.set(x, (addedCount.get(x) || 0) + 1);
    }
    const addedTags = [...addedCount.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "pl"));
    body.innerHTML = `<h2>${st.cancelled ? "Refresh stopped" : "Refresh finished"}</h2>${counts}
      ${changes.length ? `<div class="sync-head"><b>${pending ? "Proposed changes" : "Changed"}</b>${pending ? `<label><input type="checkbox" id="sync-all" checked> all</label>` : ""}</div>
      <div class="sync-list">${changes.map((r) => `<div class="sync-row">${pending && !r.applied ? `<input type="checkbox" data-bid="${r.id}" checked>` : `<span class="st done">✓</span>`}
        <div><div class="t"><a href="#" data-open-book="${r.id}">${esc(r.title)}</a> <small>${esc(authorsText(r.authors, ""))}</small></div>
        <div class="diff" data-diff="${r.id}">${r.cover_url ? `<img class="sync-cover" src="${esc(r.cover_url)}" referrerpolicy="no-referrer" alt="" title="New cover">` : ""}${st.tags !== false ? (pending && !r.applied ? tagDiffPick(r) : tagDiff(r.old || [], r.new || [])) : ""}</div></div></div>`).join("")}</div>
      <p class="hint"><span class="chip added">${t("new")}</span> ${t("tags added")} · <span class="chip removed">${t("old")}</span> ${t("tags removed")}${pending && st.tags !== false ? ` · ${t("click a tag to cross it out (or keep a removed one)")}` : ""}</p>
      ${pending && st.tags !== false && addedTags.length ? `<div class="tag-bulk"><b>${t("New tags in these changes")}</b> <span class="hint">${t("click to leave a tag out everywhere")}</span>
        <div class="tag-pick">${addedTags.map(([tg, c]) => `<button type="button" class="chip added pickable" data-all-tag="${esc(tg)}">${esc(tg)} <small>${c}</small></button>`).join(" ")}</div>
        <label class="block-tags"><input type="checkbox" id="sync-block"> ${t("Never add the crossed-out tags again")}</label></div>` : ""}` : `<p>No tag changes needed.</p>`}
      ${missing.length ? `<details><summary>${missing.length} book${missing.length === 1 ? "" : "s"} couldn't be matched — match them by hand</summary><div class="sync-list small">
        ${missing.map((r) => `<div><a href="#" data-open-book="${r.id}">${esc(r.title)}</a> <small>${esc((r.authors || []).join(", "))}${r.error ? " — " + esc(r.error) : ""}</small></div>`).join("")}</div></details>` : ""}
      <div class="modal-actions"><button type="button" class="btn" data-x>Close</button>${pending ? `<button type="button" class="btn primary" data-apply>Apply selected</button>` : ""}</div>`;
    $("#sync-all", body)?.addEventListener("change", (e) => $$("[data-bid]", body).forEach((c) => (c.checked = e.target.checked)));
    $$(".diff .pickable", body).forEach((c) => c.onclick = () => c.classList.toggle(c.dataset.kind === "old" ? "kept" : "excluded"));
    $$("[data-all-tag]", body).forEach((c) => c.onclick = () => {
      const on = c.classList.toggle("excluded");
      $$(`.diff .pickable[data-kind="new"]`, body).filter((x) => x.dataset.tag === c.dataset.allTag).forEach((x) => x.classList.toggle("excluded", on));
    });
    $("[data-apply]", body)?.addEventListener("click", async () => {
      const ids = $$("[data-bid]", body).filter((c) => c.checked).map((c) => Number(c.dataset.bid));
      if (!ids.length) return toast("Nothing selected", true);
      const tags = {};
      for (const id of ids) {
        const d = $(`[data-diff="${id}"]`, body);
        if (!d || !d.querySelector(".pickable")) continue;
        const keepNew = $$('.pickable[data-kind="new"]:not(.excluded)', d).map((c) => c.dataset.tag);
        const keepOld = $$('.pickable[data-kind="old"].kept', d).map((c) => c.dataset.tag);
        tags[id] = [...keepOld, ...keepNew];
      }
      const crossed = new Set($$('.pickable[data-kind="new"].excluded', body).map((c) => c.dataset.tag));
      $$("[data-all-tag].excluded", body).forEach((c) => crossed.add(c.dataset.allTag));
      const block = $("#sync-block", body)?.checked ? [...crossed] : [];
      const r = await api("/api/tags/sync/apply", { method: "POST", json: { book_ids: ids, tags, block } });
      toast(t("Books updated: {0}", r.applied));
      loadSidebar(); if (state.route === "library" || state.route === "shelf") renderLibrary();
      watchTagSync(true);
    });
  }
  $("[data-x]", body).onclick = () => dlg.close();
  $$("[data-open-book]", body).forEach((a) => a.onclick = (e) => { e.preventDefault(); dlg.close(); openBook(Number(a.dataset.openBook)); });
  if (!dlg.open) dlg.showModal();
}

/* ───────────────────────── repair library ───────────────────────── */
async function repairDialog() {
  const dlg = $("#modal"), body = $("#modal-body");
  body.onsubmit = (e) => e.preventDefault(); body.onkeydown = null; body.dataset.view = "repair";
  body.innerHTML = `<h2>Repair library</h2><div class="loading"><span class="spinner"></span> Checking every book against its file names…</div>`;
  if (!dlg.open) dlg.showModal();
  let items, tagCase, ignoredCount;
  try { const r = await api("/api/maintenance/repair"); items = r.books; tagCase = r.tag_case; ignoredCount = r.ignored || 0; } catch (e) { body.innerHTML = `<h2>Repair library</h2><p class="err">${esc(e.message)}</p>`; return; }
  const names = (a) => esc((a || []).join(", "));
  body.innerHTML = `<h2>Repair library</h2>
    ${items.length ? `<p><span>${plural(items.length, "book")} don't match their files — usually from a wrong lubimyczytac match.</span>
      <span>Title and author are restored from the file names, wrong details (series, description, ISBN, tags, rating, cover) are cleared, wrongly paired files are separated, and each EPUB is paired with its own KEPUB again.</span>
      <span>Nothing changes until you click Repair.</span> <span>If a book is actually fine, click Ignore.</span></p>
      <div class="sync-head"><b>Proposed fixes</b><label><input type="checkbox" id="rp-all" checked> all</label></div>
      <div class="sync-list">${items.map((it) => `<div class="sync-row rp-row"><input type="checkbox" data-bid="${it.book_id}" checked>
        <div><div class="t"><span class="chip removed">${esc(it.current_title)}</span> <small>${names(it.current_authors)}</small>${it.split ? ` <span class="fmt-badge">split</span>` : ""}</div>
        ${it.groups.map((g) => `<div class="diff" style="align-items:center">→ <b>${esc(g.title)}</b> <small>${names(g.authors)}</small>
          ${g.files.map((f) => `<span class="fmt-badge" title="${esc(f.name)}">${esc(f.format.toUpperCase())}</span>`).join("")}</div>`).join("")}
        </div><button type="button" class="btn small" data-ignore="${it.book_id}" title="This book is fine – stop warning about it">Ignore</button></div>`).join("")}</div>
      <p class="hint">After repairing, use ✦ / “Match with lubimyczytac” to fill in details again — matches are now double-checked against the title and author.</p>`
    : `<p>✓ Every book matches its files.</p>`}
    ${ignoredCount ? `<p class="hint"><a href="#" data-show-ignored>${plural(ignoredCount, "ignored book")}</a> – not shown here.</p>` : ""}
    ${tagCase.length ? `<p><b>${plural(tagCase.length, "tag")}</b> exist in different capitalisation (${tagCase.slice(0, 6).map((g) => esc(g.join(" / "))).join(", ")}${tagCase.length > 6 ? "…" : ""}) and will be merged into the most used spelling.</p>` : ""}
    <div class="modal-actions"><button type="button" class="btn" data-x>Close</button>${items.length || tagCase.length ? `<button type="button" class="btn primary" data-go>${items.length ? "Repair selected" : "Merge tag spellings"}</button>` : ""}</div>`;
  $("[data-x]", body).onclick = () => dlg.close();
  $("[data-show-ignored]", body)?.addEventListener("click", (e) => { e.preventDefault(); ignoredRepairDialog(); });
  $$("[data-ignore]", body).forEach((b) => b.onclick = async () => {
    try {
      await ignoreRepair([Number(b.dataset.ignore)], true);
      toast("Ignored");
      if (isHomeView()) { $("#repair-notice")?.remove(); repairBanner(); }
      repairDialog();
    } catch (e) { toast(e.message, true); }
  });
  $("#rp-all", body)?.addEventListener("change", (e) => $$("[data-bid]", body).forEach((c) => (c.checked = e.target.checked)));
  $("[data-go]", body)?.addEventListener("click", async (e) => {
    const ids = $$("[data-bid]", body).filter((c) => c.checked).map((c) => Number(c.dataset.bid));
    if (!ids.length && !tagCase.length) return toast("Nothing selected", true);
    e.target.innerHTML = `<span class="spinner"></span> Repairing…`; e.target.disabled = true;
    try {
      const r = await api("/api/maintenance/repair", { method: "POST", json: { book_ids: ids, tags_only: !ids.length } });
      toast(`Repaired ${plural(r.restored, "book")}${r.split ? `, separated ${r.split}` : ""}${r.merged ? `, re-paired ${r.merged}` : ""}${r.tags ? `, merged ${plural(r.tags, "tag spelling")}` : ""}`);
      await loadSidebar(); router(); repairDialog();
    } catch (err) { toast(err.message, true); e.target.disabled = false; e.target.textContent = "Repair selected"; }
  });
}
async function repairBanner() {
  try {
    const items = (await api("/api/maintenance/repair")).books;
    if (!items.length || !$("#home-rows")) return;
    $("#repair-notice")?.remove();
    $("#home-rows").insertAdjacentHTML("beforebegin", `<div class="notice" id="repair-notice">⚠️ ${plural(items.length, "book")} don't match their files (probably wrong lubimyczytac matches).
      <button class="btn small primary" style="margin-left:8px" id="repair-open">Review &amp; repair</button>
      <button class="notice-x" id="repair-dismiss" title="Hide – these books are fine">✕</button></div>`);
    $("#repair-open").onclick = repairDialog;
    $("#repair-dismiss").onclick = async () => {
      try {
        await ignoreRepair(items.map((i) => i.book_id), true);
        $("#repair-notice")?.remove();
        toast("Hidden. Ignored books can be restored in Settings → Repair library.");
      } catch (e) { toast(e.message, true); }
    };
  } catch (e) { /* ignore */ }
}
function ignoreRepair(ids, on) {
  return api("/api/maintenance/repair/ignore", { method: "POST", json: { book_ids: ids, ignore: on } });
}
async function ignoredRepairDialog() {
  const dlg = $("#modal"), body = $("#modal-body");
  body.innerHTML = `<h2>Ignored books</h2><div class="loading"><span class="spinner"></span> Loading…</div>`;
  if (!dlg.open) dlg.showModal();
  let items;
  try { items = (await api("/api/maintenance/repair?ignored=1")).books; } catch (e) { body.innerHTML = `<h2>Ignored books</h2><p class="err">${esc(e.message)}</p>`; return; }
  body.innerHTML = `<h2>Ignored books</h2>
    <p class="hint">These books don't match their file names, but you marked them as fine. They come back automatically if the book or its files change.</p>
    ${items.length ? `<div class="sync-list">${items.map((it) => `<div class="sync-row rp-row"><span></span>
      <div><b>${esc(it.current_title)}</b> <small>${esc((it.current_authors || []).join(", "))}</small></div>
      <button type="button" class="btn small" data-unignore="${it.book_id}">Restore</button></div>`).join("")}</div>` : `<p>Nothing ignored.</p>`}
    <div class="modal-actions"><button type="button" class="btn" data-back>Back</button><button type="button" class="btn" data-x>Close</button></div>`;
  $("[data-x]", body).onclick = () => dlg.close();
  $("[data-back]", body).onclick = repairDialog;
  $$("[data-unignore]", body).forEach((b) => b.onclick = async () => {
    try { await ignoreRepair([Number(b.dataset.unignore)], false); ignoredRepairDialog(); } catch (e) { toast(e.message, true); }
  });
}

/* ───────────────────────── discover (Anna's Archive) ───────────────────────── */
function renderDiscover(params = {}) {
  const s = state.stats;
  if (s.shelfmark) return renderShelfmarkDiscover(params);
  const lang = params.lang ?? s.aa_default_lang ?? "pl";
  const ext = params.ext ?? s.aa_default_ext ?? "epub";
  const source = params.source ?? s.search_source ?? "auto";
  $("#view").innerHTML = `<div class="view-head"><div><h1>Discover</h1><div class="sub">Search Anna's Archive or LibGen and send books straight to your library.</div></div></div>
    ${s.aa_api_key ? "" : `<div class="notice">No <b>AA_API_KEY</b> configured — downloads fall back to LibGen mirrors and may fail for some books. A membership key makes downloads fast and reliable.</div>`}
    <form class="discover-form" id="aa-form">
      <input type="search" name="q" placeholder="Title, author or ISBN…" value="${esc(params.q || "")}" autofocus>
      <select name="lang">${[["", "Any language"], ["pl", "Polish"], ["en", "English"], ["de", "German"], ["fr", "French"], ["es", "Spanish"], ["ru", "Russian"], ["uk", "Ukrainian"]].map(([v, l]) => `<option value="${v}" ${v === lang ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select name="ext">${[["", "Any format"], ["epub", "EPUB"], ["mobi", "MOBI"], ["azw3", "AZW3"], ["fb2", "FB2"], ["pdf", "PDF"]].map(([v, l]) => `<option value="${v}" ${v === ext ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select name="source" title="Where to search">${[["auto", "Auto"], ["libgen", "LibGen"], ["annas", "Anna's Archive"]].map(([v, l]) => `<option value="${v}" ${v === source ? "selected" : ""}>${l}</option>`).join("")}</select>
      <button class="btn primary">Search</button>
    </form>
    <form class="discover-form" id="link-form" style="margin-top:-8px">
      <input name="link" placeholder="…or paste an Anna's Archive / LibGen book link or MD5 to download it directly" style="flex:1;min-width:240px">
      <button class="btn">⬇ Add by link</button>
    </form><div id="aa-results"></div>`;
  markActiveNav();
  const form = $("#aa-form");
  form.onsubmit = (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(form)); history.replaceState(null, "", link("discover", f)); aaSearch(f); };
  $("#link-form").onsubmit = async (e) => {
    e.preventDefault();
    const input = e.target.link;
    if (!input.value.trim()) return;
    try {
      await api("/api/downloads", { method: "POST", json: { link: input.value.trim() } });
      input.value = "";
      toast("Queued — watch it on the Downloads page");
      api("/api/stats").then((s) => { if (s.downloads) pollDownloads(); }).catch(() => {});
    } catch (err) { toast(err.message, true); }
  };
  if (params.q) aaSearch({ q: params.q, lang, ext, source });
}
async function aaSearch(f) {
  const box = $("#aa-results");
  const where = { libgen: "LibGen", annas: "Anna's Archive" }[f.source] || "Anna's Archive / LibGen";
  box.innerHTML = `<div class="loading"><span class="spinner"></span> Searching ${where}…</div>`;
  let data, res;
  try { data = await api("/api/aa/search?" + new URLSearchParams(f)); res = data.results || []; }
  catch (e) { box.innerHTML = `<div class="notice">Search failed: ${esc(e.message)}<br>Mirror lists live in <b>AA_BASE_URLS</b> and <b>LIBGEN_BASE_URLS</b> (comma-separated, tried in order).</div>`; return; }
  const notice = data.notice ? `<div class="notice">${esc(data.notice)}</div>` : "";
  if (!res.length) { box.innerHTML = `${notice}<div class="empty-state"><div class="big">🔭</div><h2>No results</h2>Try fewer words, another language or any format.</div>`; return; }
  box.innerHTML = notice + `<div class="results">${res.map((r, i) => `<div class="result">
      ${r.cover_url ? `<div class="cover" data-gt="${esc(r.title)}" data-ga="${esc(r.author)}"><img loading="lazy" src="${esc(r.cover_url)}" referrerpolicy="no-referrer" alt="" onload="this.classList.add('loaded')" onerror="genCover(this)"></div>` : coverHTML({ title: r.title, authors: [r.author] })}
      <div><div class="t">${esc(r.title)}</div><div class="a">${esc(r.author)}</div>
        <div class="tagline">${[r.source === "libgen" ? "LibGen" : r.source === "annas" ? "Anna's" : "", r.ext, r.lang, r.size, r.year].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        <div class="meta" title="${esc(r.meta)}">${esc((r.meta || "").slice(0, 140))}</div></div>
      <div>${r.in_library ? `<span class="st done">In library</span>` : `<button class="btn primary" data-dl="${i}">⬇ Get</button>`}</div></div>`).join("")}</div>`;
  $$("[data-dl]", box).forEach((btn) => btn.onclick = async () => {
    const r = res[Number(btn.dataset.dl)];
    try {
      await api("/api/downloads", { method: "POST", json: { md5: r.md5, title: r.title, author: r.author, ext: r.ext } });
      btn.outerHTML = `<span class="st queued">Queued</span>`;
      toast(t("“{0}” queued", r.title));
      pollDownloads();
    } catch (e) { toast(e.message, true); }
  });
}


/* ───────────────────────── discover via Shelfmark ───────────────────────── */
const SM_LANGS = [["", "Any language"], ["pl", "Polish"], ["en", "English"], ["de", "German"], ["fr", "French"], ["es", "Spanish"], ["ru", "Russian"], ["uk", "Ukrainian"]];
const SM_SORTS = [["relevance", "Most relevant"], ["downloads", "Most downloaded"], ["newest", "Newest (publication)"], ["oldest", "Oldest (publication)"],
  ["largest", "Largest file"], ["smallest", "Smallest file"], ["newest_added", "Newest added to the archive"]];
const SM_CONTENTS = [["", "Any kind"], ["book_fiction", "Fiction"], ["book_nonfiction", "Non-fiction"], ["book_comic", "Comics"], ["magazine", "Magazines"]];
const SM_EXTS = [["", "Any format"], ["epub", "EPUB"], ["mobi", "MOBI"], ["azw3", "AZW3"], ["fb2", "FB2"], ["pdf", "PDF"]];
function renderShelfmarkDiscover(params = {}) {
  const s = state.stats;
  const lang = params.lang ?? s.aa_default_lang ?? "pl";
  const ext = params.ext ?? s.aa_default_ext ?? "epub";
  $("#view").innerHTML = `<div class="view-head"><div><h1>Discover</h1><div class="sub">Search through Shelfmark. Books you get are downloaded by Shelfmark and land in your library automatically.</div></div>
      <button class="btn small" id="sm-open" type="button">Open Shelfmark ↗</button></div>
    <form class="discover-form" id="sm-form">
      <input type="search" name="q" placeholder="Title, author or ISBN…" value="${esc(params.q || "")}" autofocus>
      <select name="lang">${SM_LANGS.map(([v, l]) => `<option value="${v}" ${v === lang ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select name="ext">${SM_EXTS.map(([v, l]) => `<option value="${v}" ${v === ext ? "selected" : ""}>${l}</option>`).join("")}</select>
      <select name="source" id="sm-source" hidden title="Shelfmark source"></select>
      <button class="btn primary">Search</button>
      <div class="sm-more">
        <input name="author" placeholder="${esc(t("Author"))}" value="${esc(params.author || "")}" aria-label="${esc(t("Author"))}">
        <input name="title" placeholder="${esc(t("Title"))}" value="${esc(params.title || "")}" aria-label="${esc(t("Title"))}">
        <select name="sort" title="${esc(t("Sort by"))}">${SM_SORTS.map(([v, l]) => `<option value="${v}" ${v === (params.sort || "relevance") ? "selected" : ""}>${esc(t(l))}</option>`).join("")}</select>
        <select name="content" title="${esc(t("Kind"))}">${SM_CONTENTS.map(([v, l]) => `<option value="${v}" ${v === (params.content || "") ? "selected" : ""}>${esc(t(l))}</option>`).join("")}</select>
      </div>
    </form><div id="aa-results"></div>`;
  markActiveNav();
  $("#sm-open").onclick = () => openShelfmark($("#sm-form").q.value);
  const form = $("#sm-form");
  loadShelfmarkSources(params.source);
  const collect = () => {
    const f = Object.fromEntries(new FormData(form));
    for (const k of Object.keys(f)) if (!f[k] && !["lang", "ext"].includes(k)) delete f[k];
    if (f.sort === "relevance") delete f.sort;
    return f;
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    const f = collect();
    if (!f.q && !f.author && !f.title) { form.q.focus(); return; }
    history.replaceState(null, "", link("discover", f)); smSearch(f);
  };
  // changing the order or kind re-runs the search right away
  for (const n of ["sort", "content"]) form[n].onchange = () => { if (form.q.value || form.author.value || form.title.value) form.requestSubmit(); };
  if (params.q || params.author || params.title) smSearch({ ...collect() });
}
async function loadShelfmarkSources(selected) {
  const sel = $("#sm-source");
  let d;
  try { d = await fetch("/api/shelfmark/sources").then((r) => r.json()); } catch (e) { return; }
  if (!sel) return;
  if (!d.ok) {
    $("#aa-results").innerHTML = $("#aa-results").innerHTML || `<div class="notice">${esc(d.error || "Shelfmark is not reachable.")}</div>`;
    return;
  }
  if (d.sources.length > 1) {
    sel.innerHTML = d.sources.map((x) => `<option value="${esc(x.name)}" ${x.name === selected ? "selected" : ""}>${esc(x.label)}</option>`).join("");
    sel.hidden = false;
  } else if (!d.sources.length) {
    $("#aa-results").innerHTML = `<div class="notice">Shelfmark has no enabled source that can be searched directly. Turn one on in Shelfmark's settings (e.g. Direct Download).</div>`;
  }
}
async function smSearch(f) {
  const box = $("#aa-results");
  box.innerHTML = `<div class="loading"><span class="spinner"></span> Shelfmark is searching… this can take up to a minute.</div>`;
  let data;
  try { data = await api("/api/shelfmark/search?" + new URLSearchParams(f)); }
  catch (e) { if ($("#aa-results") === box) box.innerHTML = `<div class="notice">Search failed: ${esc(e.message)}</div>`; return; }
  if ($("#aa-results") !== box) return; // navigated away meanwhile
  const res = data.results || [];
  const notice = (data.errors || []).length ? `<div class="notice">${data.errors.map(esc).join("<br>")}</div>` : "";
  if (!res.length) { box.innerHTML = `${notice}<div class="empty-state"><div class="big">🔭</div><h2>No results</h2>Try fewer words, another language or any format.</div>`; return; }
  const total = data.total && Number(data.total) > res.length
    ? `<div class="notice sm-narrow">${esc(t("Showing {0} of {1} results.", res.length, data.total))} ${esc(t("Shelfmark returns only the first {0} – narrow the search with Author or Title, or change the order to see others.", res.length))}
        ${f.q && !f.author && !f.title ? `<span class="sm-narrow-acts"><button type="button" class="btn small" data-narrow="author">${esc(t("Search “{0}” as author", f.q))}</button><button type="button" class="btn small" data-narrow="title">${esc(t("Search “{0}” as title", f.q))}</button></span>` : ""}</div>`
    : "";
  box.innerHTML = notice + total + `<div class="results">${res.map((r, i) => `<div class="result">
      ${r.cover_url ? `<div class="cover" data-gt="${esc(r.title)}" data-ga="${esc(r.author)}"><img loading="lazy" src="${esc(r.cover_url)}" alt="" onload="this.classList.add('loaded')" onerror="genCover(this)"></div>` : coverHTML({ title: r.title, authors: [r.author] })}
      <div><div class="t">${r.info_url ? `<a href="${esc(r.info_url)}" target="_blank" rel="noopener noreferrer">${esc(r.title)}</a>` : esc(r.title)}</div><div class="a">${esc(r.author)}</div>
        <div class="tagline">${[r.source_label, (r.ext || "").toUpperCase(), r.lang, r.size, r.year].filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        ${r.publisher ? `<div class="meta">${esc(r.publisher)}</div>` : ""}</div>
      <div>${r.in_library ? `<span class="st done">In library</span>` : `<button class="btn primary" data-sm="${i}">⬇ Get</button>`}</div></div>`).join("")}</div>`;
  $$("[data-narrow]", box).forEach((btn) => btn.onclick = () => {
    const form = $("#sm-form"); if (!form) return;
    form[btn.dataset.narrow].value = form.q.value; form.q.value = "";
    form.requestSubmit();
  });
  $$("[data-sm]", box).forEach((btn) => btn.onclick = async () => {
    const r = res[Number(btn.dataset.sm)];
    btn.disabled = true;
    try {
      await api("/api/shelfmark/download", { method: "POST", json: { token: r.token } });
      btn.outerHTML = `<span class="st queued">Sent to Shelfmark</span>`;
      toast(t("“{0}” sent to Shelfmark", r.title));
      pollShelfmark();
    } catch (e) { btn.disabled = false; toast(e.message, true); }
  });
}

let smTimer = null;
async function pollShelfmark() {
  clearTimeout(smTimer);
  if (!state.stats.shelfmark) return;
  let d;
  try { d = await fetch("/api/shelfmark/status").then((r) => r.json()); } catch (e) { return; }
  const tasks = d.tasks || [];
  const active = tasks.filter((t) => t.active).length;
  const settling = tasks.some((t) => t.status === "complete" && (t.import_state === "importing" || t.import_state === "waiting"));
  state.smIngest = d.ingest_dir || state.smIngest;
  const finishedBefore = state.smActive && active < state.smActive;
  state.smActive = active;
  state.smTasks = tasks; state.smError = d.error || "";
  refreshDlBadge();
  if (state.route === "downloads") renderShelfmarkQueue();
  if (finishedBefore) setTimeout(() => { loadSidebar(); if (state.route === "library") renderLibrary(); }, 4000); // give the ingest watcher a moment
  if (active || settling) smTimer = setTimeout(pollShelfmark, 3000);
  else if (state.route === "downloads") smTimer = setTimeout(pollShelfmark, 15000);
}
function renderShelfmarkQueue() {
  const box = $("#sm-queue");
  if (!box) return;
  const tasks = (state.smTasks || []).slice(0, 30);
  const label = { queued: "queued", resolving: "finding a mirror", locating: "finding a mirror", downloading: "downloading", complete: "done → importing", error: "failed", cancelled: "cancelled" };
  const imp = {
    imported: ["done", "in library"],
    importing: ["downloading", "done → importing"],
    waiting: ["downloading", "in the ingest folder → importing"],
    failed: ["error", "import failed"],
    missing: ["error", "not in Bookhoard's ingest folder"],
  };
  const state_ = (tk) => tk.status === "complete" && imp[tk.import_state] ? imp[tk.import_state] : [tk.status === "error" ? "error" : tk.active ? "downloading" : "", label[tk.status] || tk.status];
  const finished = (state.smTasks || []).filter((x) => !x.active).length;
  box.innerHTML = `<div class="ingest-head"><h2>Shelfmark</h2><div style="display:flex;gap:6px">${finished ? `<button class="btn small" id="smq-clear">🧹 Clear finished</button>` : ""}<button class="btn small" id="smq-open">Open Shelfmark ↗</button></div></div>
    ${state.smError ? `<div class="notice">${esc(state.smError)}</div>` : ""}
    ${tasks.length ? `<div class="results">${tasks.map((tk) => `<div class="result">
      ${tk.cover_url ? `<div class="cover" data-gt="${esc(tk.title)}" data-ga="${esc(tk.author)}"><img loading="lazy" src="${esc(tk.cover_url)}" alt="" onload="this.classList.add('loaded')" onerror="genCover(this)"></div>` : coverHTML({ title: tk.title, authors: [tk.author] })}
      <div><div class="t">${esc(tk.title)}</div><div class="a">${esc(tk.author)}</div>
        <div class="meta"><span class="st ${state_(tk)[0]}">${esc(state_(tk)[1])}</span>${tk.ext ? ` · ${esc(tk.ext.toUpperCase())}` : ""}${tk.size ? ` · ${esc(tk.size)}` : ""}</div>
        ${tk.import_state === "failed" ? `<div class="err">${esc(tk.import_error || "")} — ${t("the file was moved to")} <code>_failed</code>.</div>` : ""}
        ${tk.import_state === "missing" ? `<div class="err">${t("Shelfmark saved {0}, but the file never reached Bookhoard's ingest folder ({1}). Shelfmark's /books folder must be the same Unraid folder as Bookhoard's Ingest folder, and Shelfmark's Books output must be set to Folder.", tk.path ? `<code>${esc(tk.path)}</code>` : t("the book"), `<code>${esc(state.smIngest || "/ingest")}</code>`)}</div>` : ""}
        ${tk.status === "downloading" ? `<div class="progress ${tk.progress ? "" : "indet"}"><div style="width:${Math.round(tk.progress * 100)}%"></div></div>` : ""}
        ${tk.message && tk.status !== "complete" ? `<div class="${tk.status === "error" ? "err" : "meta"}">${esc(tk.message)}</div>` : ""}</div>
      <div style="display:flex;gap:6px">${tk.book_id ? `<button class="btn small" data-open="${tk.book_id}">Open</button>` : ""}${tk.retry ? `<button class="btn small" data-smretry="${esc(tk.id)}">Retry</button>` : ""}${tk.active ? `<button class="icon-btn" data-smcancel="${esc(tk.id)}" title="Cancel">✕</button>` : `<button class="icon-btn" data-smhide="${esc(tk.id)}" title="Remove from list" aria-label="Remove from list">✕</button>`}</div></div>`).join("")}</div>`
      : `<div class="sub">Nothing in Shelfmark's queue. Find books in <a href="#/discover" style="color:var(--accent)">Discover</a>.</div>`}`;
  $("#smq-open").onclick = () => openShelfmark();
  box.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => openBook(Number(b.dataset.open)));
  const hide = async (body) => {
    try { await api("/api/shelfmark/hide", { method: "POST", json: body }); pollShelfmark(); }
    catch (e) { toast(e.message, true); }
  };
  $("#smq-clear")?.addEventListener("click", () => hide({ finished: true }));
  $$("[data-smhide]", box).forEach((b) => b.onclick = () => { b.closest(".result").remove(); hide({ ids: [b.dataset.smhide] }); });
  $$("[data-smretry]", box).forEach((b) => b.onclick = async () => { try { await api(`/api/shelfmark/tasks/${encodeURIComponent(b.dataset.smretry)}/retry`, { method: "POST" }); pollShelfmark(); } catch (e) { toast(e.message, true); } });
  $$("[data-smcancel]", box).forEach((b) => b.onclick = async () => { try { await api(`/api/shelfmark/tasks/${encodeURIComponent(b.dataset.smcancel)}`, { method: "DELETE" }); pollShelfmark(); } catch (e) { toast(e.message, true); } });
}

/* ───────────────────────── downloads ───────────────────────── */
function openShelfmark(q = "") {
  const url = state.stats.shelfmark_url;
  if (!url) return;
  q = (q || "").trim();
  if (q && navigator.clipboard) navigator.clipboard.writeText(q).then(() => toast("Search text copied — paste it in Shelfmark"), () => {});
  window.open(url, "_blank", "noopener");
}

let ingestTimer = null;
async function renderIngest() {
  clearTimeout(ingestTimer);
  const box = $("#ingest-box");
  if (!box || state.route !== "downloads") return;
  let d;
  try { d = await api("/api/ingest"); } catch (e) { return; }
  const ago = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : new Date(t * 1000).toLocaleString(); };
  box.innerHTML = `<div class="ingest-head"><h2>Ingest folder</h2>
      <div style="display:flex;gap:6px">${d.shelfmark_url && !state.stats.shelfmark ? `<button class="btn small" id="ing-sm">Open Shelfmark ↗</button>` : ""}<button class="btn small" id="ing-scan">⟳ Scan now</button></div></div>
    <div class="sub">${d.pending_count ? `${d.pending_count} file(s) waiting to be imported…` : "Files dropped here (by you or by Shelfmark) are imported and matched automatically."}</div>
    ${d.recent.length ? `<div class="results">${d.recent.map((r) => `<div class="result" style="grid-template-columns:1fr auto">
      <div><div class="t">${esc(r.title)}</div><div class="meta">${r.error ? `<span class="st error">failed</span>` : `<span class="st done">imported</span>`} · ${esc(r.file)} · ${ago(r.at)}</div>${r.error ? `<div class="err">${esc(r.error)} — ${t("the file was moved to")} <code>_failed</code>.</div>` : ""}${r.warning ? `<div class="err">${esc(t(r.warning))}</div>` : ""}</div>
      <div>${r.book_id ? `<button class="btn small" data-open="${r.book_id}">Open</button>` : ""}</div></div>`).join("")}</div>` : ""}`;
  $("#ing-scan").onclick = async () => { const r = await api("/api/ingest/scan", { method: "POST" }); toast(r.imported ? t("Books added: {0}", r.imported) : t("Nothing new")); if (r.imported) loadSidebar(); renderIngest(); };
  if ($("#ing-sm")) $("#ing-sm").onclick = () => openShelfmark();
  box.querySelectorAll("[data-open]").forEach((b) => b.onclick = () => openBook(Number(b.dataset.open)));
  const hide = async (body) => {
    try { await api("/api/shelfmark/hide", { method: "POST", json: body }); pollShelfmark(); }
    catch (e) { toast(e.message, true); }
  };
  $("#smq-clear")?.addEventListener("click", () => hide({ finished: true }));
  $$("[data-smhide]", box).forEach((b) => b.onclick = () => { b.closest(".result").remove(); hide({ ids: [b.dataset.smhide] }); });
  const seen = state.ingestSeen ?? d.recent.length;
  if (d.recent.length > seen) loadSidebar();
  state.ingestSeen = d.recent.length;
  ingestTimer = setTimeout(renderIngest, d.pending_count ? 3000 : 10000);
}

let dlTimer = null;
async function renderDownloads() {
  markActiveNav();
  const view = $("#view");
  if (!$("#dl-list")) { view.innerHTML = `<div class="view-head"><div><h1>Downloads</h1><div class="sub">Finished books are imported and matched automatically.</div></div></div>${state.stats.shelfmark ? `<div id="sm-queue" class="ingest-box sm-queue"></div>` : ""}<div id="dl-list" class="results"></div><div id="ingest-box" class="ingest-box"></div>`; renderIngest(); if (state.stats.shelfmark) { renderShelfmarkQueue(); pollShelfmark(); } }
  const list = await api("/api/downloads");
  updateDlBadge(list);
  $("#dl-list").innerHTML = list.length ? list.map((d) => `<div class="result" style="grid-template-columns:1fr auto">
      <div><div class="t">${esc(d.title || d.md5)}</div><div class="a">${esc(d.author || "")}</div>
        <div class="meta"><span class="st ${d.status}">${d.status}</span> · ${esc((d.ext || "").toUpperCase())} · ${new Date(d.created_at * 1000).toLocaleString()}</div>
        ${d.status === "downloading" ? `<div class="progress ${d.progress ? "" : "indet"}"><div style="width:${Math.round(d.progress * 100)}%"></div></div>` : ""}
        ${d.error ? `<div class="err">${esc(d.error)}</div>` : ""}</div>
      <div style="display:flex;gap:6px">${d.book_id ? `<button class="btn small" data-open="${d.book_id}">Open</button>` : ""}
        ${d.status === "error" ? `<button class="btn small" data-retry="${d.id}">Retry</button>` : ""}
        ${d.status !== "downloading" ? `<button class="icon-btn" data-rm="${d.id}" title="Remove from list">✕</button>` : ""}</div></div>`).join("")
    : state.stats.shelfmark ? "" : `<div class="empty-state"><div class="big">⬇</div><h2>No downloads yet</h2>Find something in <a href="#/discover" style="color:var(--accent)">Discover</a>.</div>`;
  $$("[data-open]").forEach((b) => b.onclick = () => openBook(Number(b.dataset.open)));
  $$("[data-retry]").forEach((b) => b.onclick = async () => { await api(`/api/downloads/${b.dataset.retry}/retry`, { method: "POST" }); renderDownloads(); pollDownloads(); });
  $$("[data-rm]").forEach((b) => b.onclick = async () => { await api(`/api/downloads/${b.dataset.rm}`, { method: "DELETE" }); renderDownloads(); });
}
function updateDlBadge(list) {
  const active = list.filter((d) => d.status === "queued" || d.status === "downloading").length;
  state.dlActive = active;
  refreshDlBadge();
  return active;
}
function refreshDlBadge() {
  const n = (state.dlActive || 0) + (state.smActive || 0);
  $("#dl-badge").hidden = !n;
  $("#dl-badge").textContent = n;
}
async function pollDownloads() {
  clearTimeout(dlTimer);
  try {
    const list = await api("/api/downloads");
    const before = state.dlActive || 0;
    const active = updateDlBadge(list);
    if (state.route === "downloads") renderDownloads();
    if (before && active < before) { loadSidebar(); if (state.route === "library") renderLibrary(); }
    if (active) dlTimer = setTimeout(pollDownloads, 2500);
  } catch (e) { /* ignore */ }
}

/* ───────────────────────── modals ───────────────────────── */
function formModal(html, setup) {
  return new Promise((resolve) => {
    const dlg = $("#modal"), body = $("#modal-body");
    body.innerHTML = html;
    delete body.dataset.view;
    body.noValidate = true;
    body.onsubmit = (e) => {
      e.preventDefault();
      const v = e.submitter ? e.submitter.value : "ok";
      if (v === "ok" && !body.reportValidity()) return;
      dlg.close(v || "cancel");
    };
    body.onkeydown = (e) => {
      if (e.key === "Enter" && e.target.tagName === "INPUT") {
        e.preventDefault();
        if (body.reportValidity()) dlg.close("ok");
      }
    };
    setup?.(body);
    const onClose = () => {
      dlg.removeEventListener("close", onClose);
      if (dlg.returnValue === "ok") {
        const data = Object.fromEntries(new FormData(body));
        resolve(data);
      } else resolve(null);
    };
    dlg.returnValue = "";
    dlg.addEventListener("close", onClose);
    dlg.showModal();
  });
}
async function confirmModal(title, text, okLabel = "OK") {
  const r = await formModal(`<h2>${esc(title)}</h2><p>${esc(text)}</p><div class="modal-actions"><button value="cancel" class="btn">Cancel</button><button value="ok" class="btn primary">${esc(okLabel)}</button></div>`);
  return r !== null;
}
function koreaderHelp() {
  const url = `${location.origin}/opds/`;
  formModal(`<h2>Connect KOReader</h2>
    <p>Your library is published as an OPDS catalog. On the Kobo, in KOReader:</p>
    <ol class="steps"><li>Open the <b>Search</b> menu (magnifier) → <b>OPDS catalog</b>.</li>
      <li>Tap <b>＋</b> to add a catalog and enter:</li></ol>
    <div class="code">${esc(url)}</div>
    <ol class="steps" start="3"><li>Enter your Bookhoard username and password (the ones you log in with here).</li>
      <li>Browse <i>Recently added</i>, <i>Bookshelves</i>, <i>Authors</i>, <i>Tags</i> — or search — and tap a book to download it.</li></ol>
    <p style="font-size:13px;color:var(--muted)">Use your server's LAN address (e.g. http://192.168.1.20:8080/opds/), not “localhost”. Set KOReader's download folder in the catalog settings.</p>
    <div class="modal-actions"><button value="cancel" class="btn primary">Done</button></div>`);
}

/* ───────────────────────── upload ───────────────────────── */
async function uploadFiles(files) {
  files = [...files];
  if (!files.length) return;
  toast(t("Uploading files: {0}…", files.length));
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  try {
    const r = await api("/api/upload", { method: "POST", body: fd });
    toast(t("Books added: {0}", r.imported.length));
    await loadSidebar();
    if (state.route === "library") renderLibrary();
    setTimeout(() => { loadSidebar(); if (state.route === "library") renderLibrary(); }, 8000); // metadata arrives async
  } catch (e) { toast(e.message, true); }
}


/* ───────────────────────── settings ───────────────────────── */
const ACCENTS = [
  { id: "coral",    name: "Coral",    l: "#f0483e", d: "#ff5a4f", l2: "#ff7a59", d2: "#ff8a65" },
  { id: "orange",   name: "Orange",   l: "#ee6a12", d: "#ff8a2a", l2: "#ffa040", d2: "#ffb057" },
  { id: "amber",    name: "Amber",    l: "#c98500", d: "#ffb31a", l2: "#f2b705", d2: "#ffd060" },
  { id: "green",    name: "Green",    l: "#1f9d55", d: "#34c86b", l2: "#58c26e", d2: "#6fe08b" },
  { id: "teal",     name: "Teal",     l: "#0f8f95", d: "#2cc4c9", l2: "#2fb3a6", d2: "#5fd8cc" },
  { id: "blue",     name: "Blue",     l: "#0a6cff", d: "#3a8dff", l2: "#40a0ff", d2: "#6ab4ff" },
  { id: "indigo",   name: "Indigo",   l: "#4f46e5", d: "#7c74ff", l2: "#7a6cf0", d2: "#a29bff" },
  { id: "violet",   name: "Violet",   l: "#9333ea", d: "#b467ff", l2: "#c06cf0", d2: "#d39bff" },
  { id: "pink",     name: "Pink",     l: "#e0337a", d: "#ff5c9a", l2: "#ff6fa0", d2: "#ff8fb6" },
  { id: "graphite", name: "Graphite", l: "#3a3a3c", d: "#c7c7cc", l2: "#636366", d2: "#e5e5ea" },
];
const COVER_SIZES = { s: ["124px", "92px"], m: ["156px", "108px"], l: ["196px", "136px"] };
function lsGet(k, d) { try { return localStorage.getItem(k) ?? d; } catch (e) { return d; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
function accentVars(id, custom) {
  if (id === "custom" && custom) {
    return { "--acc-l": custom, "--acc-d": `color-mix(in srgb, ${custom} 82%, white)`,
             "--acc2-l": `color-mix(in srgb, ${custom} 72%, #ffd9b8)`, "--acc2-d": `color-mix(in srgb, ${custom} 62%, white)` };
  }
  const a = ACCENTS.find((x) => x.id === id) || ACCENTS[0];
  return { "--acc-l": a.l, "--acc-d": a.d, "--acc2-l": a.l2, "--acc2-d": a.d2 };
}
function setAccent(id, custom) {
  const vars = accentVars(id, custom);
  for (const [k, v] of Object.entries(vars)) document.documentElement.style.setProperty(k, v);
  lsSet("bookhoard-accent", id);
  if (custom) lsSet("bookhoard-accent-custom", custom);
  lsSet("bookhoard-accent-vars", JSON.stringify(vars));
}
function setDarkStyle(v) { document.documentElement.dataset.dark = v; lsSet("bookhoard-dark", v); }
function setCoverSize(v) {
  const [w, m] = COVER_SIZES[v] || COVER_SIZES.m;
  const vars = { "--cover-w": w, "--cover-w-m": m };
  for (const [k, x] of Object.entries(vars)) document.documentElement.style.setProperty(k, x);
  lsSet("bookhoard-cover-size", v); lsSet("bookhoard-cover-vars", JSON.stringify(vars));
}
function segmented(id, options, current) {
  return `<div class="theme-switch" id="${id}" role="radiogroup">${options.map(([v, l, t]) => `<button data-v="${v}" class="${v === current ? "active" : ""}" ${t ? `title="${esc(t)}"` : ""}>${l}</button>`).join("")}</div>`;
}
function wireSegmented(id, fn) {
  $("#" + id).onclick = (e) => {
    const b = e.target.closest("button[data-v]"); if (!b) return;
    $$(`#${id} button`).forEach((x) => x.classList.toggle("active", x === b));
    fn(b.dataset.v);
  };
}
function setRow(label, hint, control, extra = "") {
  return `<div class="set-row" ${extra}><div class="lbl">${label}${hint ? `<small>${hint}</small>` : ""}</div><div class="ctl">${control}</div></div>`;
}
function toggleHTML(id, on) { return `<label class="switch"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span></span></label>`; }
function selectHTML(id, opts, cur) { return `<select id="${id}">${opts.map(([v, l]) => `<option value="${esc(String(v))}" ${String(v) === String(cur) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`; }
const LANG_NAMES = () => ({ "": t("Any language"), pl: t("Polish"), en: t("English"), de: t("German"), fr: t("French"), es: t("Spanish"), ru: t("Russian"), uk: t("Ukrainian") });
const EXT_NAMES = () => ({ "": t("Any format"), epub: "EPUB", mobi: "MOBI", azw3: "AZW3", fb2: "FB2", pdf: "PDF" });

const SETTINGS_CATS = [
  ["account", "👤", "Account", false], ["appearance", "🎨", "Appearance", false], ["reader", "📖", "Reader", false],
  ["metadata", "✦", "Metadata", true], ["library", "🗂", "Files and authors", true], ["koreader", "📚", "KOReader / OPDS", true],
  ["downloads", "⬇", "Downloads", true], ["users", "👥", "Users", true], ["maintenance", "🛠", "Backup and tools", true],
];
function showSettingsCat(cat) {
  const allowed = SETTINGS_CATS.filter(([, , , admin]) => !admin || state.me?.is_admin !== false).map(([c]) => c);
  if (!allowed.includes(cat)) cat = allowed[0];
  $$(".settings [data-cat]").forEach((el) => { el.hidden = el.dataset.cat !== cat; });
  $$(".set-nav [data-go-cat]").forEach((a) => a.classList.toggle("active", a.dataset.goCat === cat));
  const on = $(".set-nav a.active");
  if (on && window.matchMedia("(max-width: 900px)").matches) on.scrollIntoView({ inline: "center", block: "nearest" });
  try { sessionStorage.setItem("bookhoard-settings-cat", cat); } catch (e) { /* ignore */ }
  history.replaceState(null, "", `#/settings?c=${cat}`);
}
async function renderSettings(params = {}) {
  markActiveNav();
  const s = state.stats || {};
  const accent = lsGet("bookhoard-accent", "coral");
  const custom = lsGet("bookhoard-accent-custom", "#0a84ff");
  const theme = document.documentElement.dataset.theme || "auto";
  const rp = readerPrefs();
  const navItem = ([c, ic, label, admin]) => `<a href="#/settings?c=${c}" data-go-cat="${c}" class="${admin ? "admin-only" : ""}"><i>${ic}</i>${esc(t(label))}</a>`;
  $("#view").innerHTML = `<div class="view-head"><div><h1>${t("Settings")}</h1><div class="sub">${t("Appearance, home page and reader settings are saved in this browser. Server settings apply to everyone.")}</div></div></div>
  <div class="settings-layout">
  <nav class="set-nav" aria-label="${esc(t("Settings"))}">
    <div class="set-nav-group">${t("You")}</div>${SETTINGS_CATS.filter((x) => !x[3]).map(navItem).join("")}
    <div class="set-nav-group admin-only">${t("Server – for everyone")}</div>${SETTINGS_CATS.filter((x) => x[3]).map(navItem).join("")}
  </nav>
  <div class="settings">
    <section class="set-card" id="set-account" data-cat="account"><h2>${t("Account & KOReader sync")}</h2><div class="loading"><span class="spinner"></span></div></section>

    <section class="set-card" data-cat="account"><h2>${t("App on your phone")}</h2><div class="sub">${t("Bookhoard can be installed like an app: its own icon on the home screen, full screen, without the browser bar.")}</div>
      ${isStandalone() ? `<div class="notice">✓ ${t("You're using the installed app.")}</div>` : `
      <div class="set-tools"><button class="btn primary" id="set-install" ${state.installPrompt ? "" : "hidden"}>📲 ${t("Install Bookhoard")}</button></div>
      <ul class="install-help">
        <li><b>iPhone / iPad (Safari):</b> ${t("tap Share ⬆ → “Add to Home Screen”.")}</li>
        <li><b>Android (Chrome):</b> ${t("menu ⋮ → “Install app” (or “Add to Home screen”).")}</li>
        <li><b>${t("Computer")} (Chrome / Edge):</b> ${t("the install icon at the right of the address bar.")}</li>
      </ul>
      ${location.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(location.hostname) ? `<div class="hint">⚠ ${t("Full installation (offline page, faster loading) needs HTTPS – e.g. through Tailscale or a reverse proxy. Over plain http:// you can still add it to the home screen.")}</div>` : ""}`}
    </section>

    <section class="set-card" data-cat="appearance"><h2>${t("Appearance")}</h2><div class="sub">${t("Theme, colours and layout.")}</div>
      ${setRow(t("Language"), "", segmented("set-lang", [["pl", "Polski"], ["en", "English"]], LANG).replace('class="theme-switch"', 'class="theme-switch notranslate"'))}
      ${setRow(t("Theme"), "", segmented("set-theme", [["light", "☀ " + t("Light")], ["auto", t("Auto"), t("Follow the system")], ["dark", "☾ " + t("Dark")]], theme))}
      ${setRow(t("Accent colour"), t("Buttons, links, badges and highlights."), `<div class="swatches" id="set-accent">${ACCENTS.map((a) => `<button class="swatch ${a.id === accent ? "active" : ""}" data-accent="${a.id}" title="${t(a.name)}" aria-label="${t(a.name)}" style="--c1:${a.l};--c2:${a.l2}"></button>`).join("")}
          <label class="swatch-custom ${accent === "custom" ? "active" : ""}" title="${t("Custom colour")}"><input type="color" id="set-accent-custom" value="${esc(custom)}" aria-label="${t("Custom colour")}"></label></div>`)}
      ${setRow(t("Dark mode style"), t("True black suits OLED screens; dim is softer."), segmented("set-dark", [["black", t("True black")], ["dim", t("Dim grey")]], lsGet("bookhoard-dark", "black")))}
      ${setRow(t("Cover size"), t("How big covers are in the library grid."), segmented("set-cover", [["s", t("Small")], ["m", t("Medium")], ["l", t("Large")]], lsGet("bookhoard-cover-size", "m")))}
      ${setRow(t("Preview"), "", `<div class="set-preview"><button class="btn primary">${t("Primary")}</button><button class="btn">${t("Button")}</button><span style="background:var(--accent-soft);color:var(--accent);padding:4px 10px;border-radius:99px;font-size:13px;font-weight:600">fantasy</span><a href="#/settings" style="color:var(--accent);font-weight:600">${t("Link")}</a></div>`)}
    </section>

    <section class="set-card" data-cat="appearance"><h2>${t("Home page")}</h2><div class="sub">${t("Which rows the home page shows, and in what order. Shelves are in the side menu.")}</div>
      <div id="set-home" class="home-rows-list"></div>
    </section>

    <section class="set-card" data-cat="appearance"><h2>${t("Library")}</h2><div class="sub">${t("How books and authors are shown.")}</div>
      ${setRow(t("Author names"), t("Everywhere in the app and in sorting labels."), segmented("set-names", [["first", t("First Last")], ["surname", t("Last, First")]], state.nameOrder))}
    </section>

    <section class="set-card" data-cat="reader"><h2>${t("Reader")}</h2><div class="sub">${t("Defaults for the book preview. You can also change them while reading (Aa).")}</div>
      ${setRow(t("Open in a new tab"), t("The “Read” button opens the book in its own browser tab."), toggleHTML("set-r-newtab", readerNewTab()))}
      ${setRow(t("Theme"), "", segmented("set-r-theme", [["light", t("Light")], ["sepia", t("Sepia")], ["dark", t("Dark")]], rp.theme))}
      ${setRow(t("Font"), "", selectHTML("set-r-font", [["serif", t("Serif")], ["book", t("Book (Palatino)")], ["sans", t("Sans-serif")], ["mono", t("Monospace")]], rp.font))}
      ${setRow(t("Text size"), "", `<div class="range"><input type="range" id="set-r-size" min="70" max="200" step="10" value="${rp.size}"><span id="set-r-size-v">${rp.size}%</span></div>`)}
      ${setRow(t("Line spacing"), "", segmented("set-r-line", [["1.4", t("Tight")], ["1.65", t("Normal")], ["1.9", t("Relaxed")], ["2.2", t("Wide")]], String(rp.line)))}
      ${setRow(t("Page width"), "", segmented("set-r-width", [["narrow", t("Narrow")], ["normal", t("Normal")], ["wide", t("Wide")]], rp.width))}
      ${setRow(t("Justify text"), "", toggleHTML("set-r-justify", rp.justify))}
    </section>

    <section class="set-card admin-only server" id="set-meta" data-cat="metadata"><h2>${t("Metadata sources")}</h2><div class="loading"><span class="spinner"></span></div></section>
    <section class="set-card admin-only server" id="set-tags" data-cat="metadata"><h2>${t("Tags")}</h2><div class="loading"><span class="spinner"></span></div></section>
    <section class="set-card admin-only server" id="set-files" data-cat="library"><h2>${t("Files and covers")}</h2><div class="loading"><span class="spinner"></span></div></section>
    <section class="set-card admin-only server" id="set-authors" data-cat="library"><h2>${t("Authors and series")}</h2><div class="loading"><span class="spinner"></span></div></section>
    <section class="set-card admin-only server" id="set-downloads" data-cat="downloads"><h2>${t("Downloads")}</h2><div class="loading"><span class="spinner"></span></div></section>
    <section class="set-card admin-only server" data-cat="koreader" id="set-opds"><h2>${t("KOReader / OPDS")}</h2><div class="sub">${t("What your e-reader sees in the catalog.")}</div><div class="loading"><span class="spinner"></span></div></section>

    <section class="set-card admin-only" id="set-users" data-cat="users"><h2>${t("Users")}</h2><div class="sub">${t("Everyone has their own shelves, reading progress and statistics. Only admins can change books and settings.")}</div><div class="loading"><span class="spinner"></span></div></section>

    <section class="set-card admin-only" data-cat="maintenance"><h2>${t("Backup")}</h2><div class="sub">${t("Database, covers and author photos – shelves, tags, metadata and settings. E-book files are not included.")}</div>
      <div class="set-tools">
        <a class="btn primary" href="/api/backup" download>⬇ ${t("Download backup")}</a>
        <label class="btn">⬆ ${t("Restore from backup…")}<input type="file" id="set-restore" accept=".zip,application/zip" hidden></label>
      </div>
    </section>

    <section class="set-card admin-only" data-cat="maintenance"><h2>${t("Tools")}</h2><div class="sub">${t("Maintenance and devices.")}</div>
      <div class="set-tools">
        <button class="btn" id="set-koreader">📖 ${t("Connect KOReader")}</button>
        <button class="btn" id="set-sync">⟳ ${t("Refresh tags / covers")}</button>
        <button class="btn" id="set-repair">🛠 ${t("Repair library")}</button>
        <button class="btn" id="set-dupes">🔍 ${t("Find duplicates")}</button>
        <a class="btn" href="#/library?nocover=1">🖼 ${t("Books without a cover")}</a>
      </div>
    </section>

    <section class="set-card admin-only" data-cat="maintenance"><h2>${t("Server")}</h2><div class="sub">${t("Logins, keys and folders are set in the container (Unraid: Docker → Bookhoard → Edit).")}</div>
      <dl class="set-info">
        <dt>${t("Library")}</dt><dd>${esc(t("{0} books · {1} authors · {2} files · {3} GB", s.books ?? 0, s.authors ?? 0, s.files ?? 0, ((s.bytes || 0) / 1073741824).toFixed(2)))}</dd>
        <dt>${t("Downloads via")}</dt><dd>${s.shelfmark ? `Shelfmark · <span id="set-sm-state" style="color:var(--muted)">${t("checking…")}</span>` : t("Anna's Archive / LibGen (built in)")}</dd>
        <dt>${t("Anna's Archive key")}</dt><dd>${s.aa_api_key ? t("set") : t("not set")}</dd>
      </dl>
    </section>
  </div></div>`;
  let startCat = params.c;
  try { startCat = startCat || sessionStorage.getItem("bookhoard-settings-cat"); } catch (e) { /* ignore */ }
  showSettingsCat(startCat || "account");
  $(".set-nav").onclick = (e) => {
    const a = e.target.closest("[data-go-cat]"); if (!a) return;
    e.preventDefault(); showSettingsCat(a.dataset.goCat); window.scrollTo({ top: 0 });
  };

  // appearance
  wireSegmented("set-lang", (l) => { if (l !== LANG) setLang(l); });
  wireSegmented("set-theme", setTheme);
  wireSegmented("set-dark", setDarkStyle);
  wireSegmented("set-cover", setCoverSize);
  wireSegmented("set-names", (o) => setNameOrder(o));
  $("#set-accent").onclick = (e) => {
    const b = e.target.closest("[data-accent]"); if (!b) return;
    setAccent(b.dataset.accent);
    $$("#set-accent .swatch, #set-accent .swatch-custom").forEach((x) => x.classList.toggle("active", x === b));
  };
  $("#set-accent-custom").oninput = (e) => {
    setAccent("custom", e.target.value);
    $$("#set-accent .swatch").forEach((x) => x.classList.remove("active"));
    $("#set-accent .swatch-custom").classList.add("active");
  };

  // home rows
  const drawHome = () => {
    const rows = homeLayout();
    $("#set-home").innerHTML = rows.map((r, i) => `<div class="home-row-item ${r.hidden ? "off" : ""}" data-key="${esc(r.key)}">
        <label class="switch"><input type="checkbox" ${r.hidden ? "" : "checked"} data-hk="${esc(r.key)}"><span></span></label>
        <span class="nm">${{ continue: "📖", recent: "🆕", series: "📚", authors: "✒️", all: "🗂" }[r.key] || ""} ${esc(t(r.label))}</span>
        <button class="icon-btn" data-mv="-1" data-i="${i}" ${i === 0 ? "disabled" : ""} aria-label="${t("Move up")}">↑</button>
        <button class="icon-btn" data-mv="1" data-i="${i}" ${i === rows.length - 1 ? "disabled" : ""} aria-label="${t("Move down")}">↓</button></div>`).join("");
  };
  drawHome();
  $("#set-home").onclick = (e) => {
    const mv = e.target.closest("[data-mv]");
    if (mv) {
      const rows = homeLayout(); const i = Number(mv.dataset.i); const j = i + Number(mv.dataset.mv);
      if (j < 0 || j >= rows.length) return;
      [rows[i], rows[j]] = [rows[j], rows[i]]; saveHomeLayout(rows); drawHome();
    }
  };
  $("#set-home").onchange = (e) => {
    const k = e.target.dataset.hk; if (!k) return;
    const rows = homeLayout(); const r = rows.find((x) => x.key === k); r.hidden = !e.target.checked; saveHomeLayout(rows); drawHome();
  };

  // reader
  const rset = (k, v) => { const p = readerPrefs(); p[k] = v; saveReaderPrefs(p); };
  $("#set-r-newtab").onchange = (e) => lsSet("bookhoard-reader-newtab", e.target.checked ? "1" : "0");
  wireSegmented("set-r-theme", (v) => rset("theme", v));
  wireSegmented("set-r-line", (v) => rset("line", Number(v)));
  wireSegmented("set-r-width", (v) => rset("width", v));
  $("#set-r-font").onchange = (e) => rset("font", e.target.value);
  $("#set-r-justify").onchange = (e) => rset("justify", e.target.checked);
  $("#set-r-size").oninput = (e) => { $("#set-r-size-v").textContent = e.target.value + "%"; rset("size", Number(e.target.value)); };

  // backup
  $("#set-restore").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (!f) return;
    if (!(await confirmModal(t("Restore from backup?"), t("Shelves, tags, metadata and settings will be replaced with the ones from “{0}”. Your current data is saved first as an automatic backup.", f.name), t("Restore")))) return;
    const fd = new FormData(); fd.append("file", f);
    try {
      const r = await api("/api/backup/restore", { method: "POST", body: fd });
      toast(t("Restored: {0} books", r.books));
      await loadSidebar(); renderSettings();
    } catch (err) { toast(err.message, true); }
  };

  // tools
  $("#set-koreader").onclick = koreaderHelp;
  $("#set-repair").onclick = repairDialog;
  $("#set-dupes").onclick = duplicatesDialog;
  $("#set-sync").onclick = () => $("#sync-tags").click();

  $("#set-install")?.addEventListener("click", async () => {
    const p = state.installPrompt; if (!p) return;
    p.prompt(); const r = await p.userChoice.catch(() => null);
    if (r?.outcome === "accepted") { state.installPrompt = null; toast(t("Installed")); }
  });
  renderAccount();
  if (state.me?.is_admin === false) return;
  renderUsers();
  renderServerSettings(s);
  if (s.shelfmark) {
    try {
      const d = await fetch("/api/shelfmark/sources").then((r) => r.json());
      const el = $("#set-sm-state");
      if (el) el.innerHTML = d.ok ? `<span class="st done">${t("connected")}</span> · ${esc(d.sources.map((x) => x.label).join(", ") || t("no searchable sources"))}` : `<span class="st error">${esc(d.error)}</span>`;
    } catch (e) { /* ignore */ }
  }
}

/* ───────────────────────── reading statistics ───────────────────────── */
async function renderStats(params = {}) {
  markActiveNav();
  const view = $("#view");
  view.innerHTML = `<div class="loading"><span class="spinner"></span> Loading…</div>`;
  let st;
  try { st = await api("/api/reading/stats" + (params.year ? `?year=${params.year}` : "")); }
  catch (e) { view.innerHTML = `<div class="empty-state"><h2>${t("Statistics")}</h2>${esc(e.message)}</div>`; return; }
  const MONTHS = LANG === "pl" ? ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]
    : ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const maxPages = Math.max(1, ...st.months.map((m) => m.pages));
  const hours = Math.floor(st.minutes / 60), mins = st.minutes % 60;
  const goalPct = st.goal ? Math.min(100, Math.round((st.finished_count / st.goal) * 100)) : 0;
  const empty = !st.pages && !st.finished_count;
  view.innerHTML = `<div class="view-head"><div><h1>📊 ${t("Statistics")}</h1>
      <div class="sub">${t("From KOReader's progress sync and the web reader. Pages and time are estimates.")}</div></div>
      <div class="actions"><a class="btn primary" href="${link("wrapped", { year: st.year })}">✨ ${t("Year in review")}</a>${selectHTML("st-year", st.years.map((y) => [y, y]), st.year)}</div></div>
    ${empty ? `<div class="notice">${t("Nothing yet for this year. Connect KOReader's progress sync (Settings → Account & KOReader sync), read a little, and the numbers appear here.")}</div>` : ""}
    <div class="stat-tiles">
      <div class="stat-tile"><div class="v">${st.finished_count}</div><div class="l">${t("books finished")}</div></div>
      <div class="stat-tile"><div class="v">${st.pages.toLocaleString(LANG)}</div><div class="l">${t("pages read (est.)")}</div></div>
      <div class="stat-tile"><div class="v">${hours ? `${hours} h ` : ""}${mins} min</div><div class="l">${t("reading time (est.)")}</div></div>
      <div class="stat-tile"><div class="v">${st.days_read}</div><div class="l">${t("days with reading")}</div></div>
      <div class="stat-tile"><div class="v">${st.streak}</div><div class="l">${t("day streak")}</div></div>
      <div class="stat-tile"><div class="v">${st.reading_now}</div><div class="l">${t("reading now")}</div></div>
    </div>
    <section class="set-card goal-card"><h2>${t("Reading goal {0}", st.year)}</h2>
      ${st.goal ? `<div class="goal-bar"><div style="width:${goalPct}%"></div></div>
        <div class="sub">${esc(t("{0} of {1} books", st.finished_count, st.goal))} · ${goalPct}%</div>` : `<div class="sub">${t("Set how many books you want to read this year.")}</div>`}
      <div class="set-tools"><input type="number" id="goal-n" min="0" max="999" value="${st.goal || ""}" placeholder="24" style="width:90px"><button class="btn" id="goal-save">${t("Save goal")}</button></div>
    </section>
    <section class="set-card"><h2>${t("Pages per month")}</h2>
      <div class="month-chart">${st.months.map((m) => `<div class="mc" title="${esc(t("{0} pages · {1} finished", m.pages, m.finished))}">
        <div class="bar-wrap"><div class="bar" style="height:${Math.round((m.pages / maxPages) * 100)}%"></div></div>
        <div class="n">${m.pages ? m.pages : ""}</div><div class="m">${MONTHS[m.month - 1]}</div>${m.finished ? `<div class="f">✓${m.finished}</div>` : ""}</div>`).join("")}</div>
    </section>
    ${st.finished.length ? `<div class="row-head"><h2>${t("Finished in {0}", st.year)}</h2></div><div class="grid">${st.finished.map((b) => cardHTML(b)).join("")}</div>` : ""}`;
  $("#st-year").onchange = (e) => { location.hash = link("stats", { year: e.target.value }); };
  $("#goal-save").onclick = async () => {
    try { await api("/api/reading/goal", { method: "PUT", json: { year: st.year, books: Number($("#goal-n").value || 0) } }); renderStats({ year: st.year }); }
    catch (e) { toast(e.message, true); }
  };
}

/* ───────────────────────── year in review ───────────────────────── */
const MONTHS_FULL = () => LANG === "pl"
  ? ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień"]
  : ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = () => LANG === "pl" ? ["poniedziałki", "wtorki", "środy", "czwartki", "piątki", "soboty", "niedziele"]
  : ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"];
async function renderWrapped(params = {}) {
  markActiveNav();
  const view = $("#view");
  view.innerHTML = `<div class="loading"><span class="spinner"></span> Loading…</div>`;
  let w;
  try { w = await api("/api/reading/wrapped" + (params.year ? `?year=${params.year}` : "")); }
  catch (e) { view.innerHTML = `<div class="empty-state">${esc(e.message)}</div>`; return; }
  state.wrapped = w;
  const hours = Math.round(w.minutes / 60);
  const covers = w.books.slice(0, 15).map((b) => b.cover ? `<img src="/api/books/${b.id}/cover?thumb=1" alt="">` : `<div class="wc-blank" style="background:${b.cover_color || "#555"}"></div>`).join("");
  const fav = w.top_authors[0], genre = w.top_tags[0];
  const slide = (cls, inner) => `<section class="wslide ${cls}">${inner}</section>`;
  view.innerHTML = `<div class="wrapped">
    <div class="wrapped-top"><a class="back-link" href="${link("stats", { year: w.year })}">‹ ${t("Statistics")}</a>
      <div class="actions">${selectHTML("w-year", w.years.map((y) => [y, y]), w.year)}
        <button class="btn primary" id="w-image">⬇ ${t("Save as image")}</button>${navigator.share ? `<button class="btn" id="w-share">↗ ${t("Share")}</button>` : ""}</div></div>
    ${!w.finished_count && !w.pages ? `<div class="notice">${t("Nothing read yet in {0} – the year in review fills in as KOReader syncs your reading.", w.year)}</div>` : ""}
    ${slide("w1", `<div class="k">${esc(t("Your {0} in books", w.year))}</div>
      <div class="big">${w.finished_count}</div><div class="l">${esc(finishedLabel(w.finished_count))}</div>
      ${w.goal ? `<div class="sub2">${esc(t("Goal: {0} – {1}%", w.goal, Math.min(999, Math.round((w.finished_count / w.goal) * 100))))}</div>` : ""}
      ${covers ? `<div class="wcovers">${covers}</div>` : ""}`)}
    ${slide("w2", `<div class="pair"><div><div class="big">${w.pages.toLocaleString(LANG)}</div><div class="l">${t("pages")}</div></div>
      <div><div class="big">${hours}</div><div class="l">${t("hours of reading")}</div></div></div>
      <div class="pair"><div><div class="big">${w.days_read}</div><div class="l">${t("days with a book")}</div></div>
      <div><div class="big">${w.best_streak}</div><div class="l">${t("days in a row – best streak")}</div></div></div>
      ${w.best_month ? `<div class="sub2">${esc(t("Most pages in {0}", MONTHS_FULL()[w.best_month - 1]))}${w.weekday != null ? " · " + esc(t("you read most on {0}", WEEKDAYS()[w.weekday])) : ""}</div>` : ""}`)}
    ${fav || genre ? slide("w3", `${fav ? `<div class="k">${t("Author of the year")}</div><div class="name">${esc(an(fav.name))}</div><div class="l">${esc(t(plural(fav.count, "book")))}</div>` : ""}
      ${w.top_tags.length ? `<div class="k" style="margin-top:28px">${t("Favourite genres")}</div><div class="chips-w">${w.top_tags.map((x) => `<span>${esc(x.name)} <b>${x.count}</b></span>`).join("")}</div>` : ""}`) : ""}
    ${w.longest_book || w.fastest ? slide("w4", `${w.longest_book ? `<div class="k">${t("Longest book")}</div><div class="name">${esc(w.longest_book.title)}</div><div class="l">${esc(t("{0} pages", w.longest_book.pages))} · ${esc(authorsText(w.longest_book.authors, ""))}</div>` : ""}
      ${w.fastest ? `<div class="k" style="margin-top:28px">${t("Read fastest")}</div><div class="name">${esc(w.fastest.title)}</div><div class="l">${esc(t(plural(w.fastest.days, "day")))}</div>` : ""}
      ${w.first ? `<div class="k" style="margin-top:28px">${t("First and last of the year")}</div><div class="l">${esc(w.first.title)} → ${esc(w.last.title)}</div>` : ""}`) : ""}
    ${w.books.length ? `<div class="row-head"><h2>${t("Finished in {0}", w.year)}</h2></div><div class="grid">${w.books.map((b) => cardHTML(b)).join("")}</div>` : ""}
  </div>`;
  $("#w-year").onchange = (e) => { location.hash = link("wrapped", { year: e.target.value }); };
  $("#w-image").onclick = async () => {
    try { const blob = await wrappedImage(w); downloadBlob(blob, `bookhoard-${w.year}.png`); } catch (e) { toast(e.message, true); }
  };
  $("#w-share")?.addEventListener("click", async () => {
    try {
      const blob = await wrappedImage(w);
      const file = new File([blob], `bookhoard-${w.year}.png`, { type: "image/png" });
      if (navigator.canShare?.({ files: [file] })) await navigator.share({ files: [file], title: t("Your {0} in books", w.year) });
      else downloadBlob(blob, file.name);
    } catch (e) { if (e.name !== "AbortError") toast(e.message, true); }
  });
}
function finishedLabel(n) {
  if (LANG !== "pl") return n === 1 ? "book finished" : "books finished";
  const f = n === 1 ? 0 : (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) ? 1 : 2;
  return ["przeczytana książka", "przeczytane książki", "przeczytanych książek"][f];
}
function downloadBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}
async function wrappedImage(w) {
  // a 1080×1920 picture (phone "story" size) drawn on a canvas – covers come from this server
  const W = 1080, H = 1920, c = document.createElement("canvas");
  c.width = W; c.height = H;
  const g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement);
  const accent = css.getPropertyValue("--accent").trim() || "#f2473f";
  const grad = g.createLinearGradient(0, 0, W, H);
  grad.addColorStop(0, "#14171f"); grad.addColorStop(0.55, "#1f2433"); grad.addColorStop(1, accent);
  g.fillStyle = grad; g.fillRect(0, 0, W, H);
  const font = (wgt, px) => `${wgt} ${px}px -apple-system, "Segoe UI", Inter, Roboto, sans-serif`;
  const text = (s, x, y, wgt, px, color = "#fff", align = "left", maxW = W - 160) => {
    g.font = font(wgt, px); g.fillStyle = color; g.textAlign = align;
    let str = String(s);
    while (g.measureText(str).width > maxW && str.length > 3) str = str.slice(0, -2) + "…";
    g.fillText(str, x, y);
  };
  text("BOOKHOARD", 80, 130, 800, 34, "rgba(255,255,255,.6)");
  text(t("Your {0} in books", w.year), 80, 220, 800, 64);
  text(String(w.finished_count), 80, 430, 900, 210);
  text(finishedLabel(w.finished_count), 80, 500, 600, 46, "rgba(255,255,255,.85)");
  // covers
  const books = w.books.filter((b) => b.cover).slice(0, 12);
  const imgs = await Promise.all(books.map((b) => new Promise((res) => {
    const im = new Image(); im.onload = () => res(im); im.onerror = () => res(null); im.src = `/api/books/${b.id}/cover?thumb=1`;
  })));
  const cw = 200, ch = 300, gap = 26, cols = 4, x0 = (W - (cols * cw + (cols - 1) * gap)) / 2;
  imgs.filter(Boolean).forEach((im, i) => {
    const x = x0 + (i % cols) * (cw + gap), y = 580 + Math.floor(i / cols) * (ch + gap);
    g.save(); g.shadowColor = "rgba(0,0,0,.45)"; g.shadowBlur = 24; g.shadowOffsetY = 10;
    g.beginPath(); g.roundRect ? g.roundRect(x, y, cw, ch, 12) : g.rect(x, y, cw, ch); g.fillStyle = "#333"; g.fill(); g.restore();
    g.save(); g.beginPath(); g.roundRect ? g.roundRect(x, y, cw, ch, 12) : g.rect(x, y, cw, ch); g.clip();
    const s = Math.max(cw / im.width, ch / im.height); g.drawImage(im, x + (cw - im.width * s) / 2, y + (ch - im.height * s) / 2, im.width * s, im.height * s); g.restore();
  });
  const rows = Math.ceil(Math.min(12, imgs.filter(Boolean).length) / cols);
  let y = 580 + rows * (ch + gap) + 130;
  if (!rows) y = 680;
  const stat = (v, l, x) => { text(v, x, y, 900, 92); text(l, x, y + 56, 600, 32, "rgba(255,255,255,.75)", "left", 420); };
  stat(w.pages.toLocaleString(LANG), t("pages"), 80); stat(String(Math.round(w.minutes / 60)), t("hours of reading"), 560);
  y += 190;
  stat(String(w.days_read), t("days with a book"), 80); stat(String(w.best_streak), t("days in a row"), 560);
  y += 190;
  const fav = w.top_authors[0];
  if (fav && y < H - 200) { text(t("Author of the year"), 80, y, 700, 32, "rgba(255,255,255,.7)"); text(an(fav.name), 80, y + 64, 800, 56); y += 150; }
  if (w.top_tags.length && y < H - 140) { text(t("Favourite genres"), 80, y, 700, 32, "rgba(255,255,255,.7)"); text(w.top_tags.slice(0, 3).map((x) => x.name).join(" · "), 80, y + 60, 800, 46); }
  return new Promise((res, rej) => c.toBlob((b) => (b ? res(b) : rej(new Error("Couldn't make the image"))), "image/png"));
}

/* ───────────────────────── duplicates ───────────────────────── */
async function duplicatesDialog() {
  const dlg = $("#modal"), body = $("#modal-body");
  body.onsubmit = (e) => e.preventDefault(); body.onkeydown = null; body.dataset.view = "duplicates";
  body.innerHTML = `<h2>${t("Possible duplicates")}</h2><div class="loading"><span class="spinner"></span> ${t("Looking…")}</div>`;
  if (!dlg.open) dlg.showModal();
  let groups;
  try { groups = await api("/api/duplicates"); } catch (e) { body.innerHTML = `<h2>${t("Possible duplicates")}</h2><p class="err">${esc(e.message)}</p>`; return; }
  const why = { "same file": t("same file"), "same ISBN": t("same ISBN"), "same title and author": t("same title and author") };
  body.innerHTML = `<h2>${t("Possible duplicates")}</h2>
    ${groups.length ? `<p class="hint">${t("Pick the entry to keep; the others' files, shelves and reading progress move into it.")}</p>
    <div class="dupe-list">${groups.map((g, gi) => `<div class="dupe-group" data-g="${gi}">
      <div class="why">${g.reasons.map((r) => esc(why[r] || r)).join(" · ")}</div>
      ${g.books.map((b, i) => `<label class="dupe-book"><input type="radio" name="keep-${gi}" value="${b.id}" ${i === 0 ? "checked" : ""}>
        ${b.cover ? `<img src="/api/books/${b.id}/cover?thumb=1" alt="">` : `<span class="nocov"></span>`}
        <span><b>${esc(b.title)}</b><br><small>${esc(authorsText(b.authors, "—"))}${b.series ? " · " + esc(b.series) + (b.series_index != null ? " #" + esc(fmtIdx(b.series_index)) : "") : ""}</small><br>
        <small>${b.formats.map((f) => f.toUpperCase()).join(", ")}${b.isbn ? " · ISBN " + esc(b.isbn) : ""}${b.lc_url ? " · lubimyczytac ✓" : ""}</small></span></label>`).join("")}
      <div class="dupe-actions"><button type="button" class="btn small primary" data-merge="${gi}">${t("Merge")}</button>
        <button type="button" class="btn small" data-notdupe="${gi}">${t("Different books")}</button></div></div>`).join("")}</div>`
    : `<p>✓ ${t("No duplicates found.")}</p>`}
    <div class="modal-actions"><button type="button" class="btn" data-x>${t("Close")}</button></div>`;
  $("[data-x]", body).onclick = () => dlg.close();
  body.onclick = async (e) => {
    const m = e.target.closest("[data-merge]"), n = e.target.closest("[data-notdupe]");
    if (!m && !n) return;
    const g = groups[Number((m || n).dataset.merge ?? (m || n).dataset.notdupe)];
    const ids = g.books.map((b) => b.id);
    try {
      if (m) {
        const keep = Number($(`input[name="keep-${(m).dataset.merge}"]:checked`, body).value);
        await api("/api/books/merge", { method: "POST", json: { book_ids: ids, keep } });
        toast(t("Merged"));
      } else {
        await api("/api/duplicates/ignore", { method: "POST", json: { book_ids: ids } });
        toast(t("Won't be suggested again"));
      }
      loadSidebar(); duplicatesDialog();
    } catch (err) { toast(err.message, true); }
  };
}
async function renderAccount() {
  const box = $("#set-account"); if (!box) return;
  const me = state.me || (state.me = await api("/api/me"));
  const url = location.origin + "/kosync";
  box.innerHTML = `<h2>${t("Account & KOReader sync")}</h2><div class="sub">${me.auth ? t("Logged in as {0}", `<b class="notranslate">${esc(me.username)}</b>`) + (me.is_admin ? " · " + t("admin") : "") : t("Bookhoard has no password set, so everyone uses the admin account.")}</div>
    <div class="sync-howto">
      <b>${t("Sync reading progress with KOReader")}</b>
      <ol>
        <li>${t("On the Kobo, open a book in KOReader → menu ⚙ (tools) → Progress sync → Custom sync server.")}</li>
        <li>${t("Enter:")} <code class="copy" title="${t("Click to copy")}">${esc(url)}</code></li>
        <li>${t("Choose “Login” and use your Bookhoard user name and password:")} <code class="notranslate">${esc(me.username)}</code></li>
        <li>${t("Turn on “Auto sync”. KOReader then sends your position when you close a book or the Kobo sleeps, and offers to jump to the newest one when you open it.")}</li>
      </ol>
      <div class="hint">${t("Positions show up in “Continue reading”, on book pages and in Statistics. Books must have been downloaded from Bookhoard (via OPDS) so Bookhoard can recognise them.")}</div>
    </div>
    ${me.auth ? `<div class="set-tools" style="margin-top:14px">
      <input type="password" id="pw-cur" placeholder="${esc(t("Current password"))}" autocomplete="current-password">
      <input type="password" id="pw-new" placeholder="${esc(t("New password"))}" autocomplete="new-password">
      <button class="btn" id="pw-save">${t("Change password")}</button>
      <button class="btn" id="acct-logout">${t("Log out")}</button></div>
      <div class="hint">${t("After changing the password, log in again in KOReader's progress sync too.")}</div>` : ""}`;
  $$(".copy", box).forEach((c) => c.onclick = () => { navigator.clipboard?.writeText(c.textContent); toast(t("Copied")); });
  $("#pw-save")?.addEventListener("click", async () => {
    try {
      await api("/api/me/password", { method: "PUT", json: { current: $("#pw-cur").value, password: $("#pw-new").value } });
      toast(t("Password changed")); $("#pw-cur").value = $("#pw-new").value = "";
    } catch (e) { toast(e.message, true); }
  });
  $("#acct-logout")?.addEventListener("click", () => $("#logout")?.click());
}
async function renderUsers() {
  const box = $("#set-users"); if (!box) return;
  let list;
  try { list = await api("/api/users"); } catch (e) { box.querySelector(".loading")?.remove(); return; }
  box.innerHTML = `<h2>${t("Users")}</h2><div class="sub">${t("Everyone has their own shelves, reading progress and statistics. Only admins can change books and settings.")}</div>
    <div class="user-list">${list.map((u) => `<div class="user-row" data-uid="${u.id}">
      <span class="nm"><span class="notranslate">👤 ${esc(u.username)}</span>${u.id === state.me?.id ? ` <small>(${t("you")})</small>` : ""}</span>
      <label class="check"><input type="checkbox" data-admin ${u.is_admin ? "checked" : ""}> ${t("admin")}</label>
      <button class="btn small" data-pw>${t("Set password")}</button>
      ${u.id === state.me?.id ? "" : `<button class="btn small" data-del>🗑</button>`}</div>`).join("")}</div>
    <div class="set-tools" style="margin-top:12px">
      <input id="nu-name" placeholder="${esc(t("User name"))}" autocomplete="off">
      <input id="nu-pw" type="password" placeholder="${esc(t("Password"))}" autocomplete="new-password">
      <label class="check"><input type="checkbox" id="nu-admin"> ${t("admin")}</label>
      <button class="btn primary" id="nu-add">＋ ${t("Add user")}</button></div>`;
  $("#nu-add").onclick = async () => {
    try {
      await api("/api/users", { method: "POST", json: { username: $("#nu-name").value, password: $("#nu-pw").value, is_admin: $("#nu-admin").checked } });
      toast(t("User added")); renderUsers();
    } catch (e) { toast(e.message, true); }
  };
  box.onclick = async (e) => {
    const row = e.target.closest("[data-uid]"); if (!row) return;
    const id = Number(row.dataset.uid), name = row.querySelector(".nm .notranslate").textContent.replace("👤", "").trim();
    if (e.target.closest("[data-del]")) {
      if (!(await confirmModal(t("Delete user {0}?", name), t("Their shelves, reading progress and statistics are deleted. Books stay in the library."), t("Delete")))) return;
      try { await api(`/api/users/${id}`, { method: "DELETE" }); renderUsers(); } catch (err) { toast(err.message, true); }
    }
    if (e.target.closest("[data-pw]")) {
      const res = await formModal(`<h2>${esc(t("New password for {0}", name))}</h2>
        <input type="password" name="password" required minlength="4" autocomplete="new-password" autofocus>
        <div class="modal-actions"><button value="cancel" class="btn" formnovalidate>${t("Cancel")}</button><button value="ok" class="btn primary">${t("Save")}</button></div>`);
      if (!res) return;
      try { await api(`/api/users/${id}`, { method: "PATCH", json: { password: res.password } }); toast(t("Password changed")); } catch (err) { toast(err.message, true); }
    }
  };
  box.onchange = async (e) => {
    const row = e.target.closest("[data-uid]");
    if (!row || !e.target.matches("[data-admin]")) return;
    try { await api(`/api/users/${row.dataset.uid}`, { method: "PATCH", json: { is_admin: e.target.checked } }); toast(t("Saved")); }
    catch (err) { toast(err.message, true); renderUsers(); }
  };
}
async function renderServerSettings(stats) {
  let cfg;
  try { cfg = await api("/api/settings"); }
  catch (e) { $$(".set-card.server .loading").forEach((l) => { l.outerHTML = `<div class="notice">${esc(e.message)}</div>`; }); return; }
  if (!$("#set-meta")) return;
  const def = (k, shown) => cfg[k].overridden ? `<button class="link-btn" data-reset="${k}" title="${t("Back to the value from the template")}">${t("reset to {0}", shown ?? String(cfg[k].default))}</button>` : "";
  const shelfOpts = [["0", t("— none —")], ...cfg.DOWNLOAD_SHELF.shelves.map((x) => [String(x.id), x.name])];
  const langs = LANG_NAMES(), exts = EXT_NAMES();
  const yes = (v) => (v ? t("on") : t("off"));
  const SRC_ALL = ["lubimyczytac", "openlibrary", "googlebooks", "hardcover"];
  const chosen = String(cfg.METADATA_SOURCES.value || "").split(",").filter(Boolean);
  const srcOrder = [...chosen, ...SRC_ALL.filter((s) => !chosen.includes(s))];
  const SRC_DESC = {
    lubimyczytac: t("Polish books: the best Polish descriptions, cycles and genres."),
    openlibrary: t("Free, worldwide, many languages – uses the edition in your language when there is one."),
    googlebooks: t("Good descriptions and covers, no series. Without an API key Google's shared daily limit often runs out."),
    hardcover: t("Very good English metadata with series. Needs an API token; slower (60 requests a minute)."),
  };
  const secretRow = (k, label, hint, extra = "") => setRow(label, hint + `<div class="hint" id="st-${k}">${cfg[k].set ? "✓ " + t("Saved") + (cfg[k].from_env && !cfg[k].overridden ? " " + t("(from the template)") : "") : ""}</div>`,
    `<div class="hc-token"><input type="password" id="sec-${k}" autocomplete="off" spellcheck="false" placeholder="${esc(cfg[k].set ? "••••••••" : t("Paste it here"))}">
      ${extra}<button type="button" class="btn small primary" data-sec-save="${k}">${t("Save")}</button>
      ${cfg[k].overridden ? `<button type="button" class="btn small danger" data-sec-clear="${k}">${t("Remove")}</button>` : ""}</div>`);
  const metaLangs = { pl: t("Polish"), en: t("English"), de: t("German"), fr: t("French"), es: t("Spanish"), it: t("Italian"), cs: t("Czech"),
    uk: t("Ukrainian"), ru: t("Russian"), nl: t("Dutch"), pt: t("Portuguese"), sv: t("Swedish") };
  const card = (id, html) => { const el = $(id); if (el) el.innerHTML = html; };
  card("#set-meta", `<h2>${t("Metadata sources")}</h2><div class="sub">${t("Where titles, authors, descriptions, series, genres and covers come from. Saved for everyone.")}</div>
    <div class="set-row src-row"><div class="lbl">${t("Sources and their order")}<small>${t("Tick the sources to use and put them in order with the arrows. A book is looked up in the first one; if it isn't found there, in the next one.")} ${def("METADATA_SOURCES", cfg.METADATA_SOURCES.default)}</small></div>
      <ol class="src-list" id="src-list">${srcOrder.map((s) => `<li data-s="${s}" class="${chosen.includes(s) ? "on" : ""}">
        <label><input type="checkbox" ${chosen.includes(s) ? "checked" : ""}><span><b>${esc(SOURCE_LABELS[s])}</b><small>${esc(SRC_DESC[s])}</small></span></label>
        <span class="src-move"><button type="button" class="icon-btn" data-up aria-label="${esc(t("Up"))}">↑</button><button type="button" class="icon-btn" data-down aria-label="${esc(t("Down"))}">↓</button></span></li>`).join("")}</ol></div>
    ${setRow(t("Fill gaps from the other sources"), t("When the first source lacks something (description, cover, ISBN, pages, genres…), ask the next ones for just that.") + " " + def("METADATA_FILL_GAPS", yes(cfg.METADATA_FILL_GAPS.default)), toggleHTML("sv-METADATA_FILL_GAPS", cfg.METADATA_FILL_GAPS.value))}
    ${setRow(t("Language of editions and genres"), t("Open Library, Google Books and Hardcover use the edition in this language when there is one. Polish = genres as on lubimyczytac; other languages = English genre names.") + " " + def("METADATA_LANGUAGE", metaLangs[cfg.METADATA_LANGUAGE.default]), selectHTML("sv-METADATA_LANGUAGE", Object.entries(metaLangs), cfg.METADATA_LANGUAGE.value))}
    ${secretRow("GOOGLE_BOOKS_API_KEY", t("Google Books API key"), t("Optional, free (Google Cloud console → Books API → credentials). Without it Google often answers “daily limit reached”."))}
    ${secretRow("HARDCOVER_TOKEN", t("Hardcover API token"), t("hardcover.app → Settings → API. Needed for Hardcover."), `<button type="button" class="btn small" id="hc-test">${t("Test")}</button>`)}
    ${setRow(t("Match new books automatically"), t("Fetch metadata and covers automatically after import.") + " " + def("LC_AUTO_METADATA", yes(cfg.LC_AUTO_METADATA.default)), toggleHTML("sv-LC_AUTO_METADATA", cfg.LC_AUTO_METADATA.value))}
    ${setRow(t("Match confidence"), t("How sure an automatic match must be (higher = fewer, safer matches).") + " " + def("LC_MIN_SCORE"), `<div class="range"><input type="range" id="sv-LC_MIN_SCORE" min="0.5" max="0.95" step="0.01" value="${cfg.LC_MIN_SCORE.value}"><span id="sv-LC_MIN_SCORE-v">${Number(cfg.LC_MIN_SCORE.value).toFixed(2)}</span></div>`)}`);
  card("#set-tags", `<h2>${t("Tags")}</h2><div class="sub">${t("Which tags books get from the metadata sources and from their files.")}</div>
    ${setRow(t("Genre tags only"), t("Keep only genres (fantasy, kryminał…) from lubimyczytac and from files. Tags you type are always kept.") + " " + def("GENRE_TAGS_ONLY", yes(cfg.GENRE_TAGS_ONLY.default)), toggleHTML("sv-GENRE_TAGS_ONLY", cfg.GENRE_TAGS_ONLY.value))}
    ${setRow(t("Tags from lubimyczytac"), def("LC_TAG_SOURCE"), selectHTML("sv-LC_TAG_SOURCE", [["categories", t("Categories (genres)")], ["all", t("Categories + readers' tags")]], cfg.LC_TAG_SOURCE.value))}
    ${setRow(t("Extra genres"), t("More tags to treat as genres, comma-separated.") + " " + def("EXTRA_GENRES", "–"), `<input id="sv-EXTRA_GENRES" value="${esc(cfg.EXTRA_GENRES.value)}" placeholder="cyberpunk, post-apo">`)}
    ${setRow(t("Capitalise new tags"), t("Tags from lubimyczytac start with a capital letter (fantasy → Fantasy). Existing spellings in your library always win.") + " " + def("TAG_CAPITALIZE", yes(cfg.TAG_CAPITALIZE.default)), toggleHTML("sv-TAG_CAPITALIZE", cfg.TAG_CAPITALIZE.value))}
    ${setRow(t("Never add these tags"), t("Tags you crossed out in a lubimyczytac refresh, comma-separated. Remove a tag here to allow it again.") + " " + def("BLOCKED_TAGS", "–"), `<input id="sv-BLOCKED_TAGS" value="${esc(cfg.BLOCKED_TAGS.value)}" placeholder="${esc(t("e.g. śledztwo, Warszawa"))}">`)}`);
  card("#set-files", `<h2>${t("Files and covers")}</h2><div class="sub">${t("What Bookhoard writes into your e-book files, and how it finds covers.")}</div>
    ${setRow(t("Write metadata into EPUB files"), t("Off: Bookhoard keeps metadata in its database and your files stay untouched.") + " " + def("WRITE_EPUB_METADATA", yes(cfg.WRITE_EPUB_METADATA.default)), toggleHTML("sv-WRITE_EPUB_METADATA", cfg.WRITE_EPUB_METADATA.value))}
    ${setRow(t("Save covers in e-book files"), t("When you change a cover (or lubimyczytac brings one), it is also written into the EPUB/KEPUB, so KOReader and the Kobo show it.") + " " + def("WRITE_COVER_TO_FILES", yes(cfg.WRITE_COVER_TO_FILES.default)), toggleHTML("sv-WRITE_COVER_TO_FILES", cfg.WRITE_COVER_TO_FILES.value))}
    ${setRow(t("Look for sharper covers"), t("When lubimyczytac brings a cover (max 352×500), also check Google Books and Open Library for the same ISBN and keep the sharpest.") + " " + def("HIRES_COVERS", yes(cfg.HIRES_COVERS.default)), toggleHTML("sv-HIRES_COVERS", cfg.HIRES_COVERS.value))}
    ${setRow(t("Check the ingest folder every"), def("SCAN_INTERVAL", cfg.SCAN_INTERVAL.default + " s"), `<div class="range"><input type="number" id="sv-SCAN_INTERVAL" min="5" max="3600" value="${cfg.SCAN_INTERVAL.value}" style="width:90px"> <span>${t("seconds")}</span></div>`)}`);
  card("#set-authors", `<h2>${t("Authors and series")}</h2><div class="sub">${t("Author portraits and the books you don't have yet (from lubimyczytac).")}</div>
    ${setRow(t("Find author photos automatically"), t("In the background, look up a portrait and bio for every author: lubimyczytac first, then Wikidata/Wikimedia Commons and Open Library.") + " " + def("AUTO_AUTHOR_PHOTOS", yes(cfg.AUTO_AUTHOR_PHOTOS.default)), toggleHTML("sv-AUTO_AUTHOR_PHOTOS", cfg.AUTO_AUTHOR_PHOTOS.value))}
    ${setRow(t("Show missing volumes in series"), t("Series pages list the volumes you don't have (from lubimyczytac); click one to search for it.") + " " + def("SHOW_MISSING_VOLUMES", yes(cfg.SHOW_MISSING_VOLUMES.default)), toggleHTML("sv-SHOW_MISSING_VOLUMES", cfg.SHOW_MISSING_VOLUMES.value))}
    ${setRow(t("Show missing books on author pages"), t("Author pages list the author's books you don't have (from lubimyczytac); click one to search for it.") + " " + def("SHOW_MISSING_AUTHOR_BOOKS", yes(cfg.SHOW_MISSING_AUTHOR_BOOKS.default)), toggleHTML("sv-SHOW_MISSING_AUTHOR_BOOKS", cfg.SHOW_MISSING_AUTHOR_BOOKS.value))}
    ${setRow(t("Polish books only"), t("Missing books leave out English and other foreign-language editions listed on lubimyczytac.") + " " + def("MISSING_POLISH_ONLY", yes(cfg.MISSING_POLISH_ONLY.default)), toggleHTML("sv-MISSING_POLISH_ONLY", cfg.MISSING_POLISH_ONLY.value))}`);
  card("#set-downloads", `<h2>${t("Downloads")}</h2><div class="sub">${t("Searching and downloading books in Discover.")}</div>
    ${setRow(t("Downloads (Anna's Archive, LibGen, Shelfmark)"), t("Off by default. When on, admins can search those sites in Discover and download books into the library. You are responsible for only downloading books you're allowed to.") + " " + def("DOWNLOADS_ENABLED", yes(cfg.DOWNLOADS_ENABLED.default)), toggleHTML("sv-DOWNLOADS_ENABLED", cfg.DOWNLOADS_ENABLED.value))}
    ${setRow(t("Put downloaded books on a shelf"), t("Books from Discover / Shelfmark and the ingest folder.") + " " + def("DOWNLOAD_SHELF", t("none")), selectHTML("sv-DOWNLOAD_SHELF", shelfOpts, cfg.DOWNLOAD_SHELF.value))}
    ${setRow(t("Discover: default language"), def("AA_DEFAULT_LANG", langs[cfg.AA_DEFAULT_LANG.default]), selectHTML("sv-AA_DEFAULT_LANG", cfg.AA_DEFAULT_LANG.choices.map((v) => [v, langs[v] || v]), cfg.AA_DEFAULT_LANG.value))}
    ${setRow(t("Discover: default format"), def("AA_DEFAULT_EXT", exts[cfg.AA_DEFAULT_EXT.default]), selectHTML("sv-AA_DEFAULT_EXT", cfg.AA_DEFAULT_EXT.choices.map((v) => [v, exts[v] || v]), cfg.AA_DEFAULT_EXT.value))}
    ${stats.shelfmark ? "" : setRow(t("Discover: search in"), def("SEARCH_SOURCE"), selectHTML("sv-SEARCH_SOURCE", [["auto", t("Auto (Anna's Archive, then LibGen)")], ["libgen", "LibGen"], ["annas", "Anna's Archive"]], cfg.SEARCH_SOURCE.value))}`);
  $("#set-opds").innerHTML = `<h2>${t("KOReader / OPDS")}</h2><div class="sub">${t("What your e-reader sees in the catalog.")}</div>
    ${setRow(t("When a book has EPUB and KEPUB"), t("KEPUB is the Kobo-optimised format.") + " " + def("OPDS_FORMAT"), selectHTML("sv-OPDS_FORMAT", [["both", t("Offer both")], ["kepub", t("Offer only KEPUB")], ["epub", t("Offer only EPUB")]], cfg.OPDS_FORMAT.value))}
    ${setRow(t("Books per page"), def("OPDS_PAGE_SIZE"), selectHTML("sv-OPDS_PAGE_SIZE", [10, 20, 30, 50, 100, 200].map((n) => [n, n]), cfg.OPDS_PAGE_SIZE.value))}
    ${setRow(t("Make a KEPUB for new EPUBs"), t("A Kobo-format copy (kepubify) next to every newly imported EPUB. For books already in the library: select them and use “Make KEPUB”.") + " " + def("AUTO_KEPUB", yes(cfg.AUTO_KEPUB.default)) + `<div id="kepub-state" class="hint"></div>`, toggleHTML("sv-AUTO_KEPUB", cfg.AUTO_KEPUB.value))}`;
  api("/api/kepub").then((k) => {
    const el = $("#kepub-state"); if (!el) return;
    el.innerHTML = !k.available ? `⚠ ${t("kepubify isn't installed in this container – rebuild the image")}`
      : [k.queued ? t("{0} waiting to be converted", k.queued) : "", k.failed.length ? `${t("{0} failed", k.failed.length)} <button class="link-btn" id="kepub-retry">${t("Try again")}</button>` : ""].filter(Boolean).join(" · ");
    $("#kepub-retry")?.addEventListener("click", async () => { await api("/api/kepub", { method: "POST", json: { retry_failed: true } }); toast(t("Queued again")); renderServerSettings(state.stats); });
  }).catch(() => {});
  const save = async (k, v) => {
    try { await api("/api/settings", { method: "PUT", json: { [k]: v } }); toast(t("Saved")); state.stats = await api("/api/stats"); renderServerSettings(state.stats); if (k === "DOWNLOADS_ENABLED") loadSidebar(); }
    catch (e) { toast(e.message, true); renderServerSettings(stats); }
  };
  for (const k of Object.keys(cfg)) {
    const el = $(`#sv-${k}`); if (!el) continue;
    if (k === "LC_MIN_SCORE") {
      el.oninput = () => { $("#sv-LC_MIN_SCORE-v").textContent = Number(el.value).toFixed(2); };
      el.onchange = () => save(k, Number(el.value));
    } else if (el.type === "checkbox") el.onchange = () => save(k, el.checked);
    else el.onchange = () => save(k, el.value);
  }
  // metadata sources: tick + order
  const saveSources = () => {
    const v = $$("#src-list li").filter((li) => $("input", li).checked).map((li) => li.dataset.s);
    if (!v.length) { toast(t("Choose at least one source"), true); renderServerSettings(stats); return; }
    if (v.includes("hardcover") && !cfg.HARDCOVER_TOKEN.set) { toast(t("Save your Hardcover API token first"), true); $("#sec-HARDCOVER_TOKEN")?.focus(); renderServerSettings(stats); return; }
    save("METADATA_SOURCES", v.join(","));
  };
  $$("#src-list li").forEach((li) => {
    $("input", li).onchange = saveSources;
    $("[data-up]", li).onclick = () => { if (li.previousElementSibling) { li.parentNode.insertBefore(li, li.previousElementSibling); saveSources(); } };
    $("[data-down]", li).onclick = () => { if (li.nextElementSibling) { li.parentNode.insertBefore(li.nextElementSibling, li); saveSources(); } };
  });
  $$("[data-sec-save]").forEach((b) => b.onclick = () => {
    const k = b.dataset.secSave, v = $(`#sec-${k}`).value.trim();
    if (!v) { $(`#sec-${k}`).focus(); return; }
    save(k, v);
  });
  $$("[data-sec-clear]").forEach((b) => b.onclick = async () => {
    const k = b.dataset.secClear;
    try {
      if (cfg[k].from_env) await api(`/api/settings?key=${k}`, { method: "DELETE" });
      else {
        const json = { [k]: "" };
        if (k === "HARDCOVER_TOKEN" && chosen.includes("hardcover")) json.METADATA_SOURCES = chosen.filter((s) => s !== "hardcover").join(",") || "lubimyczytac";
        await api("/api/settings", { method: "PUT", json });
      }
      toast(t("Saved")); state.stats = await api("/api/stats"); renderServerSettings(state.stats);
    } catch (err) { toast(err.message, true); }
  });
  $$("[id^=sec-]").forEach((inp) => inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $(`[data-sec-save="${inp.id.slice(4)}"]`).click(); } }));
  $("#hc-test")?.addEventListener("click", async (e) => {
    const st = $("#st-HARDCOVER_TOKEN"); e.target.disabled = true; st.innerHTML = `<span class="spinner"></span>`;
    try { const r = await api("/api/settings/hardcover-test", { method: "POST", json: { token: $("#sec-HARDCOVER_TOKEN").value.trim() } }); st.textContent = "✓ " + t("Connected as {0}", r.user || "?"); }
    catch (err) { st.innerHTML = `<span class="err">✕ ${esc(err.message)}</span>`; }
    e.target.disabled = false;
  });
  $$("[data-reset]").forEach((b) => b.onclick = async () => {
    try { await api(`/api/settings?key=${b.dataset.reset}`, { method: "DELETE" }); toast(t("Saved")); state.stats = await api("/api/stats"); renderServerSettings(state.stats); }
    catch (e) { toast(e.message, true); }
  });
}

/* ───────────────────────── sidebar on mobile ───────────────────────── */
function closeSidebar() { $("#sidebar").classList.remove("open"); $("#scrim").classList.remove("show"); }

/* ───────────────────────── wiring ───────────────────────── */
function init() {
  document.documentElement.lang = LANG;
  const sn = $('.nav a[data-nav="series"]');
  if (sn) sn.innerHTML = `<i>📖</i><span class="notranslate">${esc(t("Series|page"))}</span>`;
  startTranslator();
  setTheme(document.documentElement.dataset.theme || "auto");
  $("#settings-btn").onclick = () => { location.hash = "#/settings"; closeSidebar(); };
  $$("#view-toggle button").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view));

  $("#search").addEventListener("input", debounce((e) => {
    state.q = e.target.value.trim();
    if (state.route !== "library" && state.route !== "shelf") { location.hash = "#/library?q=" + encodeURIComponent(state.q); return; }
    renderLibrary();
  }, 250));
  $("#view-toggle").onclick = (e) => {
    const v = e.target.closest("button")?.dataset.view; if (!v) return;
    state.view = v; localStorage.setItem("bookhoard-view", v);
    $$("#view-toggle button").forEach((b) => b.classList.toggle("active", b.dataset.view === v));
    if (state.route === "library" || state.route === "shelf") renderLibrary();
  };
  $("#upload").onchange = (e) => { uploadFiles(e.target.files); e.target.value = ""; };
  $("#new-shelf").onclick = () => editShelf(null);
  $("#manage-tags").onclick = manageTags;
  $("#sync-tags").onclick = async () => {
    const st = await api("/api/tags/sync");
    if (st.running || (st.finished && st.review && st.results.some((r) => r.status === "changed" && !r.applied))) watchTagSync(true);
    else tagSyncDialog(null);
  };
  $("#bulk-sync-tags").onclick = () => tagSyncDialog([...state.selected]);
  $("#bulk-covers").onclick = embedCoversDialog;
  $("#menu-btn").onclick = () => { $("#sidebar").classList.add("open"); $("#scrim").classList.add("show"); };
  $("#scrim").onclick = closeSidebar;
  $("#view").addEventListener("click", (e) => {
    const sc = e.target.closest("[data-scroll]");
    if (sc) {
      const row = sc.closest(".section")?.querySelector(".row-scroll");
      if (row) row.scrollBy({ left: Number(sc.dataset.scroll) * row.clientWidth * 0.85, behavior: "smooth" });
      return;
    }
    const sel = e.target.closest("[data-select]");
    if (sel) { e.stopPropagation(); return toggleSelect(Number(sel.dataset.select)); }
    const go = e.target.closest("[data-go]");
    if (go) { location.hash = go.dataset.go; return; }
    const card = e.target.closest("[data-book]");
    if (card) {
      if (state.selected.size || e.shiftKey || e.metaKey || e.ctrlKey) return toggleSelect(Number(card.dataset.book));
      openBook(Number(card.dataset.book));
    }
  });
  $("#view").addEventListener("keydown", (e) => {
    const card = e.target.closest?.("[data-book]");
    if (card && e.key === "Enter") openBook(Number(card.dataset.book));
  });

  // bulk actions
  $("#bulk-clear").onclick = clearSelection;
  $("#bulk-status").onchange = async (e) => {
    const s = e.target.value; e.target.value = "";
    if (!s) return;
    try {
      const r = await api("/api/reading/marks", { method: "PUT", json: { book_ids: [...state.selected], status: s } });
      toast(t("Status set for {0}", r.updated));
      clearSelection(); loadMyCounts();
      if (["library", "shelf"].includes(state.route) && !isHomeView()) renderLibrary();
    } catch (err) { toast(err.message, true); }
  };
  $("#bulk-shelf").onchange = async (e) => {
    let sid = e.target.value; e.target.value = "";
    if (!sid) return;
    if (sid === "new") { const s = await editShelf(null); if (!s) return; sid = s.id; }
    await api(`/api/shelves/${sid}/books`, { method: "POST", json: { book_ids: [...state.selected] } });
    toast(t("Added to the shelf: {0}", state.selected.size));
    clearSelection(); loadSidebar();
  };
  $("#bulk-merge").onclick = async () => {
    const n = state.selected.size;
    if (n < 2) return toast("Select at least two books to merge", true);
    if (!(await confirmModal(`Merge ${n} books into one?`, "Their files become formats of a single book. The entry with the best metadata is kept; shelves and tags are combined. No files are deleted.", "Merge"))) return;
    try {
      const b = await api("/api/books/merge", { method: "POST", json: { book_ids: [...state.selected] } });
      toast(t("Merged into “{0}” ({1})", b.title, b.formats.split(",").join(", ").toUpperCase()));
      clearSelection(); loadSidebar(); renderLibrary();
    } catch (e) { toast(e.message, true); }
  };
  $("#bulk-tag").onclick = async () => {
    const tag = prompt("Tag to add to the selected books:");
    if (!tag?.trim()) return;
    for (const id of state.selected) {
      const b = await api(`/api/books/${id}`);
      if (!b.tags.includes(tag.trim())) await api(`/api/books/${id}`, { method: "PATCH", json: { tags: [...b.tags, tag.trim()] } });
    }
    toast("Tag added"); clearSelection(); loadSidebar(); renderLibrary();
  };

  // keyboard
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); $("#search").focus(); }
    if (state.route === "read" && state.readerKeys && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { state.readerKeys(e); return; }
    if (e.key === "Escape" && !$("#modal").open) {
      if (state.selected.size) clearSelection();
      else if (state.route === "book" && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) closeDrawer();
    }
  });

  // drag books: onto a sidebar shelf (add) or within a shelf page (reorder)
  const DT = "application/x-bookhoard";
  document.addEventListener("dragstart", (e) => {
    const card = e.target.closest?.("[data-book]");
    if (!card) return;
    const id = Number(card.dataset.book);
    state.dragIds = state.selected.has(id) ? [...state.selected] : [id];
    e.dataTransfer.setData(DT, JSON.stringify(state.dragIds));
    e.dataTransfer.effectAllowed = "copyMove";
    card.classList.add("dragging");
  });
  document.addEventListener("dragend", () => {
    state.dragIds = null;
    $$(".dragging, .drop-target, .drag-over").forEach((el) => el.classList.remove("dragging", "drop-target", "drag-over"));
  });
  const shelfList = $("#shelf-list");
  shelfList.addEventListener("dragover", (e) => {
    const a = e.target.closest("a[data-shelf]");
    if (!a || !state.dragIds) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "copy";
    $$(".drop-target", shelfList).forEach((x) => x !== a && x.classList.remove("drop-target"));
    a.classList.add("drop-target");
  });
  shelfList.addEventListener("dragleave", (e) => e.target.closest?.("a[data-shelf]")?.classList.remove("drop-target"));
  shelfList.addEventListener("drop", (e) => {
    const a = e.target.closest("a[data-shelf]");
    if (!a || !state.dragIds) return;
    e.preventDefault(); a.classList.remove("drop-target");
    addToShelf(Number(a.dataset.shelf), state.dragIds);
    clearSelection();
  });
  const canReorder = () => state.route === "shelf" && currentSort() === "shelf" && state.view === "grid";
  $("#view").addEventListener("dragover", (e) => {
    if (!canReorder() || !state.dragIds) return;
    const card = e.target.closest("#books .card");
    if (!card) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "move";
    $$("#books .drag-over").forEach((x) => x !== card && x.classList.remove("drag-over"));
    card.classList.add("drag-over");
  });
  $("#view").addEventListener("drop", async (e) => {
    if (!canReorder() || !state.dragIds) return;
    const target = e.target.closest("#books .card");
    if (!target) return;
    e.preventDefault();
    const box = $("#books");
    const moving = state.dragIds.map((id) => box.querySelector(`.card[data-book="${id}"]`)).filter(Boolean);
    if (moving.includes(target)) return;
    const cards = [...box.children];
    const after = cards.indexOf(moving[0]) < cards.indexOf(target);
    moving.forEach((m) => after ? target.after(m) : target.before(m));
    target.classList.remove("drag-over");
    const order = [...box.querySelectorAll(".card[data-book]")].map((c) => Number(c.dataset.book));
    if (state.books.length < state.total) toast("Showing part of the shelf — order saved for the visible books");
    try { await api(`/api/shelves/${state.filters.shelf}`, { method: "PATCH", json: { order } }); loadSidebar(); }
    catch (err) { toast(err.message, true); }
  });

  // drag & drop upload
  let dragDepth = 0;
  window.addEventListener("dragenter", (e) => { if ([...e.dataTransfer.types].includes("Files")) { dragDepth++; $("#dropzone").classList.add("show"); } });
  window.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("#dropzone").classList.remove("show"); } });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; $("#dropzone").classList.remove("show"); uploadFiles(e.dataTransfer.files); });

  window.addEventListener("hashchange", router);
  // phone tab bar
  const ts = $("#tab-series"); if (ts) ts.textContent = t("Series|page");
  $("#tab-more").onclick = () => { $("#sidebar").classList.add("open"); $("#scrim").classList.add("show"); };
  // installable app (PWA): a service worker for offline/caching, and an install button in Settings
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1")) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); state.installPrompt = e; $("#set-install")?.removeAttribute("hidden"); });
  $("#bulk-kepub").onclick = async () => {
    try {
      const r = await api("/api/kepub", { method: "POST", json: { book_ids: [...state.selected] } });
      if (!r.available) toast(t("kepubify isn't installed in this container – rebuild the image"), true);
      else toast(t("KEPUB queued for {0} books – they appear within a few minutes", r.added));
      clearSelection();
    } catch (e) { toast(e.message, true); }
  };
  api("/api/me").then((me) => {
    state.me = me;
    document.body.classList.toggle("not-admin", !me.is_admin);
    $("#me-line").innerHTML = me.auth ? `<span class="notranslate">👤 ${esc(me.username)}</span> <button class="link-like" id="logout">${t("Log out")}</button>` : "";
    $("#logout")?.addEventListener("click", async () => { await api("/api/logout", { method: "POST" }).catch(() => {}); location.href = "/login"; });
  }).catch(() => {}).finally(() => loadSidebar().then(() => { router(); if (state.me?.is_admin !== false) pollShelfmark(); }));
  pollDownloads();
  watchTagSync(false);
}
/* after an update, an open tab still runs the old code: notice it and reload */
const APP_VERSION = new URL(document.currentScript?.src || location.href).searchParams.get("v");
async function checkVersion() {
  if (!APP_VERSION || document.hidden) return;
  try {
    const { version } = await (await fetch("/api/version", { cache: "no-store" })).json();
    if (version && version !== APP_VERSION && !$("#update-notice")) {
      document.body.insertAdjacentHTML("beforeend", `<div class="toast" id="update-notice" style="cursor:pointer">${t("Bookhoard was updated – click to reload")}</div>`);
      const n = $("#update-notice"); $("#toasts").append(n); n.onclick = () => location.reload();
    }
  } catch (e) { /* offline */ }
}
document.addEventListener("visibilitychange", checkVersion);
setInterval(checkVersion, 10 * 60 * 1000);
init();
