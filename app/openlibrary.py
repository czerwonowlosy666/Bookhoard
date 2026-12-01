"""Metadata from Open Library (openlibrary.org) – free, no account.

A book there is a *work* with editions in many languages. The edition in METADATA_LANGUAGE (when one
exists) gives the title, ISBN, publisher, pages, date, cover and series; the work gives description and
subjects (→ genre tags). Open Library asks for at most one request a second from an app like this one.
"""
from __future__ import annotations

import logging
import re

from . import genres, metasrc
from .config import config

log = logging.getLogger(__name__)

SITE = "https://openlibrary.org"
COVER = "https://covers.openlibrary.org/b/id/{}-{}.jpg"
LABEL = "Open Library"
_limit = metasrc.RateLimit(1.0)

# ISO 639-1 → the MARC codes Open Library uses
MARC = {"pl": "pol", "en": "eng", "de": "ger", "fr": "fre", "es": "spa", "it": "ita", "cs": "cze", "uk": "ukr",
        "ru": "rus", "nl": "dut", "pt": "por", "sv": "swe", "da": "dan", "no": "nor", "fi": "fin", "hu": "hun"}

SEARCH_FIELDS = ("key,title,subtitle,author_name,first_publish_year,isbn,cover_i,ratings_average,"
                 "number_of_pages_median,editions,editions.key,editions.title,editions.language,"
                 "editions.isbn,editions.cover_i")


def is_url(url: str | None) -> bool:
    return bool(url) and "openlibrary.org/" in url and ("/works/" in url or "/books/" in url)


def _get(path: str, params: dict | None = None):
    return metasrc.get_json(SITE + path, _limit, params)


def _cover(cover_id, size="L") -> str | None:
    try:
        return COVER.format(int(cover_id), size) if cover_id and int(cover_id) > 0 else None
    except (TypeError, ValueError):
        return None


def parse_search(data: dict) -> list[dict]:
    out = []
    for d in (data or {}).get("docs") or []:
        if not d.get("key"):
            continue
        ed = ((d.get("editions") or {}).get("docs") or [{}])[0]
        out.append({
            "id": "ol" + d["key"].rsplit("/", 1)[-1],
            "title": metasrc.clean(d.get("title")),
            "alt_titles": [metasrc.clean(ed.get("title"))] if ed.get("title") and ed.get("title") != d.get("title") else [],
            "authors": [metasrc.clean(a) for a in d.get("author_name") or [] if metasrc.clean(a)][:8],
            "url": SITE + d["key"],
            "cover_url": _cover(ed.get("cover_i") or d.get("cover_i"), "M"),
            "isbn": metasrc.isbn(*(ed.get("isbn") or [])) or metasrc.isbn(*(d.get("isbn") or [])[:20]),
            "series": None,
            "year": d.get("first_publish_year"),
            "rating": metasrc.rating10(d.get("ratings_average")),
            "source": "openlibrary",
        })
    return out


def search(q: str, limit: int = 12) -> list[dict]:
    return parse_search(_get("/search.json", {"q": q, "fields": SEARCH_FIELDS, "limit": limit,
                                              "lang": config.METADATA_LANGUAGE or "en"}))


def _queries(title: str, authors: list[str]) -> list[str]:
    from .lubimyczytac import _known_authors, _search_title
    st, known = _search_title(title), _known_authors(authors)
    return ([f"{st} {known[0]}"] if known else []) + [st]


def _gather(queries, title, authors, index=None, stop=None) -> list[dict]:
    uniq: dict[str, dict] = {}
    for q in dict.fromkeys(x for x in queries if x):
        try:
            found = metasrc.rank(search(q), title, authors, index)
        except Exception as e:
            log.info("Open Library search %r failed: %s", q, e)
            continue
        for c in found:
            if c["id"] not in uniq or c["score"] > uniq[c["id"]]["score"]:
                uniq[c["id"]] = c
        if stop is not None and uniq and max(c["score"] for c in uniq.values()) >= stop:
            break
    return sorted(uniq.values(), key=lambda c: c["score"], reverse=True)


def candidates(title: str, authors: list[str], query: str | None = None, index=None) -> list[dict]:
    found = _gather([query] if query else _queries(title, authors), title, authors, index)
    close = [c for c in found if c["score"] >= 0.45]
    return (close or found)[:15]


def by_isbn(isbn: str) -> str | None:
    """Work URL for an ISBN."""
    try:
        ed = _get(f"/isbn/{isbn}.json")
    except Exception:
        return None
    works = ed.get("works") or []
    return SITE + works[0]["key"] if works else None


def _work_key(url: str) -> str:
    m = re.search(r"/works/(OL\d+W)", url or "")
    if m:
        return m.group(1)
    m = re.search(r"/books/(OL\d+M)", url or "")
    if m:
        ed = _get(f"/books/{m.group(1)}.json")
        return ed["works"][0]["key"].rsplit("/", 1)[-1]
    raise ValueError("not an Open Library book link")


def clean_description(desc: str | None) -> str:
    """Open Library descriptions are Markdown, often with an "Also contained in:" list after a "---" line."""
    d = re.split(r"\r?\n-{3,}\s*\r?\n", desc or "")[0]
    d = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", d)  # [text](link) → text
    return metasrc.strip_html(d.replace("\r\n", "\n"))


def _pick_edition(editions: list[dict], lang: str) -> dict | None:
    code = MARC.get(lang, lang)
    mine = [e for e in editions if any((l.get("key") or "").endswith("/" + code) for l in e.get("languages") or [])]
    mine.sort(key=lambda e: (not e.get("covers"), not (e.get("isbn_13") or e.get("isbn_10")), not e.get("number_of_pages")))
    return mine[0] if mine else None


def _translator(ed: dict) -> str | None:
    for c in ed.get("contributions") or ed.get("contributors") or []:
        text = c if isinstance(c, str) else f"{c.get('name', '')} ({c.get('role', '')})"
        if re.search(r"translat|tłum", text, re.I):
            return metasrc.clean(re.sub(r"\(.*?\)", "", text))
    return None


def parse_book(work: dict, info: dict | None, editions: list[dict], lang: str) -> dict:
    """Details from a work, its search entry (authors, rating, pages) and its editions."""
    info = info or {}
    desc = work.get("description")
    desc = desc.get("value") if isinstance(desc, dict) else desc
    ed = _pick_edition(editions, lang)
    any_series = next((s for e in editions for s in e.get("series") or []), None)
    series, index = metasrc.series_from_text((ed or {}).get("series", [None])[0] if (ed or {}).get("series") else any_series)
    covers = [c for c in work.get("covers") or [] if isinstance(c, int) and c > 0]
    meta = {
        "title": metasrc.clean(work.get("title")),
        "authors": [metasrc.clean(a) for a in info.get("author_name") or [] if metasrc.clean(a)][:8],
        "description": clean_description(desc),
        "publisher": None, "series": series, "series_index": index, "series_url": None,
        "translator": None,
        "rating": metasrc.rating10(info.get("ratings_average")),
        "isbn": None,
        "tags": genres.foreign(work.get("subjects") or [], lang),
        "language": None,
        "pages": info.get("number_of_pages_median"),
        "published": str(info["first_publish_year"]) if info.get("first_publish_year") else None,
        "cover_url": _cover(covers[0]) if covers else None,
        "lc_url": f"{SITE}/works/{work.get('key', '').rsplit('/', 1)[-1]}",
        "source": "openlibrary",
        "original_title": metasrc.clean(work.get("title")),
    }
    if ed:
        meta.update({
            "title": metasrc.clean(ed.get("title")) or meta["title"],
            "isbn": metasrc.isbn(*(ed.get("isbn_13") or []), *(ed.get("isbn_10") or [])),
            "publisher": metasrc.clean((ed.get("publishers") or [None])[0]) or None,
            "pages": ed.get("number_of_pages") or meta["pages"],
            "published": metasrc.clean(ed.get("publish_date")) or meta["published"],
            "cover_url": _cover((ed.get("covers") or [None])[0]) or meta["cover_url"],
            "translator": _translator(ed),
            "language": lang,
        })
    return meta


def fetch_book(url: str) -> dict:
    key = _work_key(url)
    work = _get(f"/works/{key}.json")
    try:
        info = (_get("/search.json", {"q": f'key:"/works/{key}"',
                                      "fields": "author_name,ratings_average,number_of_pages_median,first_publish_year"})
                .get("docs") or [None])[0]
    except Exception:
        info = None
    try:
        editions = _get(f"/works/{key}/editions.json", {"limit": 100}).get("entries") or []
    except Exception:
        editions = []
    return parse_book(work, info, editions, (config.METADATA_LANGUAGE or "en").lower())


def best_match(title, authors, isbn=None, index=None) -> dict | None:
    from .lubimyczytac import EXACT
    ranked = []
    if isbn:
        url = by_isbn(metasrc.isbn(isbn) or isbn)
        if url:
            ranked.append({"id": "isbn", "url": url, "title": title, "authors": authors, "score": 0.9, "by_isbn": True})
    ranked += _gather(_queries(title, authors), title, authors, index, stop=EXACT)
    ranked.sort(key=lambda c: c["score"], reverse=True)
    return ranked[0] if ranked else None


def match(title, authors, isbn=None, min_score=None, index=None) -> dict | None:
    min_score = config.LC_MIN_SCORE if min_score is None else min_score
    best = best_match(title, authors, isbn, index)
    if not best or best["score"] < min_score:
        return None
    details = fetch_book(best["url"])
    titles = {details.get("original_title"), best.get("title"), best.get("title_match")}
    if metasrc.verify_any(details, titles, title, authors, isbn, index) < min_score:
        return None
    return details
