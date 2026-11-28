"""LibGen search (libgen.li-style mirrors from LIBGEN_BASE_URLS).

Results come back in the same shape as Anna's Archive results, so Discover and the
download queue treat them identically – downloads go through the MD5 → ads.php → get.php
path that annas.resolve() already uses.

Parsing is heuristic: it takes every table row with an `md5=` link and reads the cells by
what they look like (a format word, a size, a 4-digit year, a language name) rather than by
fixed column positions, so small layout differences between mirrors don't break it.
"""
import logging
import re
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

from . import db, http
from .config import config

log = logging.getLogger("bookhoard.libgen")
EXTS = {"epub", "mobi", "azw3", "fb2", "pdf", "djvu", "cbz", "cbr", "txt", "doc", "rtf", "azw", "lit"}
LANGS = {
    "polish": "pl", "english": "en", "german": "de", "french": "fr", "spanish": "es",
    "russian": "ru", "ukrainian": "uk", "italian": "it", "portuguese": "pt", "czech": "cs",
    "slovak": "sk", "dutch": "nl", "swedish": "sv", "norwegian": "no", "danish": "da",
    "finnish": "fi", "hungarian": "hu", "japanese": "ja", "chinese": "zh", "turkish": "tr",
    "polski": "pl", "angielski": "en",
}
MD5_RE = re.compile(r"(?:md5=|/main/|/md5/)([0-9a-fA-F]{32})")
SIZE_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(kb|mb|gb|b)\s*$", re.I)
ISBN_RE = re.compile(r"(?:\b97[89][\d-]{10,14}\b|\b\d{9}[\dXx]\b)")


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


MIRROR_HREF = re.compile(r"ads\.php|get\.php|library\.lol|/main/|annas-archive|/md5/|file\.php|series\.php|column=", re.I)


def _title_from_cell(td) -> str:
    """Longest link text in the cell that isn't a mirror/series/author/file link."""
    best = ""
    for a in td.find_all("a", href=True):
        txt = _clean(a.get_text(" "))
        if MIRROR_HREF.search(a["href"]) or re.fullmatch(r"\[\d+\]|\d+(\.\d+)?\s*\w?b", txt, re.I):
            continue
        for i in a.find_all(["i", "font"]):  # ISBNs printed inside the link
            i.decompose()
        txt = ISBN_RE.sub("", _clean(a.get_text(" "))).strip(" ;,")
        if len(txt) > len(best):
            best = txt
    return best


def parse_search(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    results, seen = [], set()
    for tr in soup.find_all("tr"):
        link = next((a for a in tr.find_all("a", href=True) if MD5_RE.search(a["href"])), None)
        if link is None:
            continue
        md5 = MD5_RE.search(link["href"]).group(1).lower()
        if md5 in seen:
            continue
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 3:
            continue
        seen.add(md5)
        texts = [_clean(td.get_text(" ")) for td in tds]

        ext = next((t.lower() for t in texts if t.lower() in EXTS), None)
        size = next((t for t in texts if SIZE_RE.match(t)), None)
        if size:
            m = SIZE_RE.match(size)
            size = f"{m.group(1).replace(',', '.')}{m.group(2).upper()}"
        year = next((t for t in texts if re.fullmatch(r"(1[5-9]|20)\d\d", t)), None)
        lang_word = next((t for t in texts if t.lower() in LANGS), None)

        # title: the cell with the longest non-mirror link text, among the first few cells
        title_idx, title = 0, ""
        for i, td in enumerate(tds[:4]):
            t = _title_from_cell(td)
            if len(t) > len(title) and t.lower() not in EXTS:
                title_idx, title = i, t
        if not title:  # no usable link anywhere – fall back to the first cell's text
            title = ISBN_RE.sub("", texts[0]).strip(" ;,")
        # author: on libgen.li the cell right after the title; on old layouts the one before
        author = ""
        auth_link = tr.find("a", href=re.compile(r"column=author"))
        if auth_link is not None:  # old libgen.rs layout links authors explicitly
            author = _clean(auth_link.parent.get_text(" ") if auth_link.parent.name == "td"
                            else auth_link.get_text(" "))
        for j in (() if author else (title_idx + 1, title_idx - 1)):
            if 0 <= j < len(texts) and texts[j] and not texts[j].isdigit() and texts[j] != title:
                author = texts[j]
                break
        publisher = texts[title_idx + 2] if title_idx + 2 < len(texts) else ""

        results.append({
            "md5": md5,
            "title": title or "(untitled)",
            "author": author[:200],
            "ext": ext,
            "size": size,
            "lang": LANGS.get((lang_word or "").lower()),
            "year": year,
            "meta": " · ".join(x for x in (publisher, year, lang_word, ext, size) if x),
            "cover_url": None,
            "source": "libgen",
        })
    return results


# LibGen mirrors come in two layouts: the newer one (libgen.li and its copies) searches with
# index.php, the older one (libgen.rs/.is/.st style) with search.php. Try both.
SEARCH_PATHS = (
    "index.php?{q}&res=100&filesuns=all",
    "search.php?{q}&res=100&view=simple&phrase=1&column=def",
)


MAX_PAGES = 5      # LibGen returns 100 rows per page
WANTED = 40        # stop paging once this many results pass the filters


def _fetch_page(base: str, q: str, page: int, layout: str | None):
    """Fetch one results page; returns (html, layout used) or raises."""
    host = base.split("//")[-1].strip("/")
    paths = [p for p in SEARCH_PATHS if layout is None or p.startswith(layout)]
    last_error = None
    for path in paths:
        url = f"{base.rstrip('/')}/" + path.format(q=urlencode({"req": q}))
        if page > 1:
            url += f"&page={page}"
        try:
            r = http.get(url, timeout=40)
        except Exception as e:
            last_error = http.describe_error(e, host)
            continue
        if "md5=" in r.text or "libgen" in r.text.lower() or "library genesis" in r.text.lower():
            return r.text, path.split("?")[0]
        last_error = f"{host}: doesn't look like LibGen (parked or blocked page?)"
    raise RuntimeError(last_error or f"{host}: no search page found")


def search_ex(q: str, lang: str | None = None, ext: str | None = None) -> dict:
    """Search LibGen, following result pages while filters leave too few results.

    Returns {"results": [...], "scanned": rows looked at, "more": True if LibGen had more pages}.
    """
    errors = []
    for base in config.LIBGEN_BASE_URLS:
        try:
            html, layout = _fetch_page(base, q, 1, None)
        except Exception as e:
            errors.append(str(e))
            continue
        rows: list[dict] = []
        seen: set[str] = set()
        kept: list[dict] = []
        page, more = 1, False
        while True:
            page_rows = [r for r in parse_search(html) if r["md5"] not in seen]
            seen.update(r["md5"] for r in page_rows)
            rows += page_rows
            kept = [x for x in rows if (not lang or not x["lang"] or x["lang"] == lang)
                    and (not ext or x["ext"] == ext)]
            more = len(page_rows) >= 50  # a full page – LibGen probably has more
            if not more or len(kept) >= WANTED or page >= MAX_PAGES or not (lang or ext):
                break
            page += 1
            try:
                html, _ = _fetch_page(base, q, page, layout)
            except Exception:
                break
        have = db.library_md5s()
        for x in kept:
            x["in_library"] = x["md5"] in have
        return {"results": kept, "scanned": len(rows), "more": more}
    raise RuntimeError("No LibGen mirror worked – " + "; ".join(errors) +
                       ". Add other mirrors to LIBGEN_BASE_URLS (comma-separated).")


def search(q: str, lang: str | None = None, ext: str | None = None) -> list[dict]:
    return search_ex(q, lang, ext)["results"]


def page_url(md5: str) -> str:
    return urljoin(config.LIBGEN_BASE_URLS[0].rstrip("/") + "/", f"ads.php?md5={md5}")
