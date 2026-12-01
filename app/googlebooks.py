"""Metadata from Google Books – free, no account (an optional API key raises the daily limit).

Google Books has editions, not works: searches prefer editions in METADATA_LANGUAGE and fall back to
any language. Good descriptions and covers; no series information.
"""
from __future__ import annotations

import logging
import re

from . import genres, metasrc
from .config import config

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/books/v1/volumes"
LABEL = "Google Books"
_limit = metasrc.RateLimit(0.5)


def is_url(url: str | None) -> bool:
    return bool(url) and "books.google." in url and "id=" in url


def _vol_id(url: str) -> str:
    m = re.search(r"[?&]id=([\w-]+)", url or "")
    if not m:
        raise ValueError("not a Google Books link")
    return m.group(1)


def book_url(vid: str) -> str:
    return f"https://books.google.com/books?id={vid}"


class QuotaError(RuntimeError):
    pass


def _get(url: str, params: dict | None = None):
    import requests
    params = dict(params or {})
    if config.GOOGLE_BOOKS_API_KEY:
        params["key"] = config.GOOGLE_BOOKS_API_KEY
    try:
        return metasrc.get_json(url, _limit, params)
    except requests.HTTPError as e:
        if getattr(e.response, "status_code", None) == 429:
            # without a key Google shares one small daily quota between everybody – it runs out often
            raise QuotaError("Google Books: daily limit reached" +
                             ("" if config.GOOGLE_BOOKS_API_KEY else " – add a free API key in Settings")) from e
        raise


def _isbns(vi: dict) -> list[str]:
    return [i.get("identifier") for i in vi.get("industryIdentifiers") or [] if i.get("type", "").startswith("ISBN")]


def _cover(links: dict | None) -> str | None:
    from .covers import _gb_best_link
    return _gb_best_link(links or {})


def parse_search(data: dict) -> list[dict]:
    out = []
    for it in (data or {}).get("items") or []:
        vi = it.get("volumeInfo") or {}
        if not vi.get("title"):
            continue
        title = metasrc.clean(vi["title"])
        out.append({
            "id": "gb" + it["id"],
            "title": title,
            "alt_titles": [f"{title}: {metasrc.clean(vi['subtitle'])}"] if vi.get("subtitle") else [],
            "authors": [metasrc.clean(a) for a in vi.get("authors") or []][:8],
            "url": book_url(it["id"]),
            "cover_url": (vi.get("imageLinks") or {}).get("thumbnail", "").replace("http://", "https://") or None,
            "isbn": metasrc.isbn(*_isbns(vi)),
            "series": None,
            "year": metasrc.year(vi.get("publishedDate")),
            "rating": metasrc.rating10(vi.get("averageRating")),
            "language": vi.get("language"),
            "source": "googlebooks",
        })
    return out


def search(q: str, lang: str | None = None, limit: int = 20) -> list[dict]:
    params = {"q": q, "maxResults": limit, "printType": "books"}
    if lang:
        params["langRestrict"] = lang
    return parse_search(_get(API, params))


def _queries(title: str, authors: list[str]) -> list[str]:
    from .lubimyczytac import _known_authors, _search_title
    st, known = _search_title(title), _known_authors(authors)
    return ([f'intitle:"{st}" inauthor:"{known[0]}"'] if known else []) + [f"{st} {known[0]}" if known else st]


def _gather(queries, title, authors, index=None, stop=None) -> list[dict]:
    from .lubimyczytac import EXACT
    lang = (config.METADATA_LANGUAGE or "").lower() or None
    uniq: dict[str, dict] = {}
    for q in dict.fromkeys(x for x in queries if x):
        for lg in dict.fromkeys([lang, None]):  # editions in the preferred language first
            try:
                found = metasrc.rank(search(q, lg), title, authors, index)
            except Exception as e:
                log.info("Google Books search %r failed: %s", q, e)
                continue
            for c in found:
                if lang and c.get("language") == lang:
                    c["score"] = round(min(1.0, c["score"] + 0.01), 3)  # same score: prefer our language
                if c["id"] not in uniq or c["score"] > uniq[c["id"]]["score"]:
                    uniq[c["id"]] = c
            if uniq and max(c["score"] for c in uniq.values()) >= (stop or EXACT):
                break
        if stop is not None and uniq and max(c["score"] for c in uniq.values()) >= stop:
            break
    return sorted(uniq.values(), key=lambda c: c["score"], reverse=True)


def candidates(title: str, authors: list[str], query: str | None = None, index=None) -> list[dict]:
    found = _gather([query] if query else _queries(title, authors), title, authors, index)
    close = [c for c in found if c["score"] >= 0.45]
    return (close or found)[:15]


def parse_volume(it: dict) -> dict:
    vi = it.get("volumeInfo") or {}
    title = metasrc.clean(vi.get("title"))
    subjects = []
    for cat in vi.get("categories") or []:
        subjects += [p.strip() for p in str(cat).split("/")]
    series, index = metasrc.series_from_text(m.group(1)) if (m := re.search(r"\(([^()]*\d[^()]*)\)\s*$", title)) else (None, None)
    return {
        "title": title, "authors": [metasrc.clean(a) for a in vi.get("authors") or []][:8],
        "description": metasrc.strip_html(vi.get("description")),
        "publisher": metasrc.clean(vi.get("publisher")) or None,
        "series": series, "series_index": index, "series_url": None, "translator": None,
        "rating": metasrc.rating10(vi.get("averageRating")),
        "isbn": metasrc.isbn(*_isbns(vi)),
        "tags": genres.foreign(subjects, (config.METADATA_LANGUAGE or "en").lower()),
        "language": vi.get("language"),
        "pages": vi.get("pageCount") or None,
        "published": vi.get("publishedDate"),
        "cover_url": _cover(vi.get("imageLinks")),
        "lc_url": book_url(it["id"]),
        "source": "googlebooks",
    }


def fetch_book(url: str) -> dict:
    return parse_volume(_get(f"{API}/{_vol_id(url)}"))


def match(title, authors, isbn=None, min_score=None, index=None) -> dict | None:
    from .lubimyczytac import EXACT
    min_score = config.LC_MIN_SCORE if min_score is None else min_score
    ranked = []
    digits = metasrc.isbn(isbn)
    if digits:
        try:
            ranked += [dict(c, score=max(c["score"], 0.9)) for c in metasrc.rank(search(f"isbn:{digits}"), title, authors, index)
                       if c.get("isbn") == digits or digits in (c.get("isbn") or "")]
        except Exception as e:
            log.info("Google Books ISBN search failed: %s", e)
    ranked += _gather(_queries(title, authors), title, authors, index, stop=EXACT)
    ranked.sort(key=lambda c: c["score"], reverse=True)
    if not ranked or ranked[0]["score"] < min_score:
        return None
    best = ranked[0]
    details = fetch_book(best["url"])
    if metasrc.verify_any(details, {best["title"], best.get("title_match")}, title, authors, isbn, index) < min_score:
        return None
    return details
