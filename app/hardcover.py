"""Metadata from hardcover.app (GraphQL API) – needs a personal API token (hardcover.app → Settings → API).

Requests run on the server only; the token never reaches the browser. Hardcover allows 60 requests a
minute, so they are spaced a second apart. Books are works with editions: an edition in
METADATA_LANGUAGE gives title, cover, ISBN, publisher, pages and date; the work gives description,
series and genres. Translated titles in the library are matched through those editions' titles.
"""
from __future__ import annotations

import json
import logging
import re

from . import genres, http, metasrc
from .config import config

log = logging.getLogger(__name__)

API = "https://api.hardcover.app/v1/graphql"
SITE = "https://hardcover.app"
LABEL = "Hardcover"
_limit = metasrc.RateLimit(1.05)


class HardcoverError(RuntimeError):
    pass


def token(value: str | None = None) -> str:
    t = (value if value is not None else config.HARDCOVER_TOKEN or "").strip()
    return t[7:].strip() if t.lower().startswith("bearer ") else t


def configured() -> bool:
    return bool(token())


def gql(query: str, variables: dict | None = None, tok: str | None = None) -> dict:
    tok = token(tok)
    if not tok:
        raise HardcoverError("no Hardcover API token – add it in Settings")
    _limit.wait()
    r = http.session().post(API, json={"query": query, "variables": variables or {}}, timeout=25,
                            headers={"Authorization": f"Bearer {tok}", "User-Agent": metasrc.USER_AGENT,
                                     "Content-Type": "application/json"})
    if r.status_code in (401, 403):
        raise HardcoverError("Hardcover refused the API token (expired or wrong?)")
    if r.status_code == 429:
        raise HardcoverError("Hardcover: too many requests – try again in a minute")
    r.raise_for_status()
    body = r.json()
    if body.get("errors"):
        raise HardcoverError("Hardcover: " + "; ".join(str(e.get("message", e)) for e in body["errors"][:3]))
    return body.get("data") or {}


def test(tok: str | None = None) -> dict:
    me = gql("query { me { username } }", tok=tok or None).get("me")
    if isinstance(me, list):
        me = me[0] if me else {}
    return {"ok": True, "user": (me or {}).get("username")}


def _json(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def book_url(slug, book_id=None) -> str | None:
    return f"{SITE}/books/{slug}" if slug else (f"{SITE}/books/{book_id}" if book_id else None)


def is_url(url: str | None) -> bool:
    return bool(url) and "hardcover.app/books/" in url


def _image(v) -> str | None:
    v = _json(v)
    if isinstance(v, dict):
        return v.get("url")
    return v if isinstance(v, str) and v.startswith("http") else None


def _lang() -> str:
    return (config.METADATA_LANGUAGE or "en").lower()


def _tags(cached_tags) -> list[str]:
    data, items = _json(cached_tags), []
    if isinstance(data, dict):
        for k, vals in data.items():
            if str(k).lower() in ("genre", "genres"):
                items += vals or []
    elif isinstance(data, list):
        items = data
    return genres.foreign([(it.get("tag") if isinstance(it, dict) else it) for it in items], _lang())


def _people(cached_contributors, author_names=None) -> tuple[list[str], str | None]:
    authors, translators = [], []
    for r in _json(cached_contributors) or []:
        if not isinstance(r, dict):
            continue
        a = r.get("author")
        name = metasrc.clean(a.get("name") if isinstance(a, dict) else r.get("name"))
        role = metasrc.clean(r.get("contribution")).lower()
        if not name:
            continue
        if not role or role in ("author", "writer"):
            authors.append(name) if name not in authors else None
        elif "translat" in role and name not in translators:
            translators.append(name)
    if not authors:
        authors = [metasrc.clean(x) for x in author_names or [] if metasrc.clean(x)]
    return authors[:8], (", ".join(translators) or None)


def _series(book_series) -> tuple[str | None, float | None]:
    best = None
    for bs in book_series or []:
        if isinstance(bs, dict) and (bs.get("series") or {}).get("name"):
            if best is None or (best.get("position") is None and bs.get("position") is not None):
                best = bs
    if not best:
        return None, None
    try:
        pos = float(best["position"]) if best.get("position") is not None else None
    except (TypeError, ValueError):
        pos = None
    return metasrc.clean(best["series"]["name"]), (int(pos) if pos is not None and pos.is_integer() else pos)


# ------------------------------------------------------------------ search

SEARCH_Q = """query($q: String!, $n: Int!) { search(query: $q, query_type: "Book", per_page: $n, page: 1) { results } }"""


def parse_hits(results) -> list[dict]:
    out = []
    for h in (_json(results) or {}).get("hits") or []:
        d = h.get("document") if isinstance(h, dict) else None
        if not d:
            continue
        fs, series = d.get("featured_series") or {}, None
        if isinstance(fs, dict) and (fs.get("series") or {}).get("name"):
            series = fs["series"]["name"] + (f" #{fs['position']:g}" if isinstance(fs.get("position"), (int, float)) else "")
        elif d.get("series_names"):
            series = d["series_names"][0]
        out.append({"id": f"hc{d.get('id')}", "hc_id": d.get("id"), "title": metasrc.clean(d.get("title")),
                    "authors": [metasrc.clean(a) for a in d.get("author_names") or [] if metasrc.clean(a)],
                    "url": book_url(d.get("slug"), d.get("id")), "cover_url": _image(d.get("image")),
                    "isbn": metasrc.isbn(*(d.get("isbns") or [])), "series": series, "year": d.get("release_year"),
                    "rating": metasrc.rating10(d.get("rating")), "source": "hardcover"})
    return out


def search(q: str, limit: int = 15) -> list[dict]:
    return parse_hits((gql(SEARCH_Q, {"q": q, "n": limit}).get("search") or {}).get("results"))


LANG_TITLES_Q = """query($ids: [Int!], $lang: String!) {
  editions(where: {book_id: {_in: $ids}, language: {code2: {_eq: $lang}}}, limit: 100) { book_id title }
}"""


def _translated_titles(cands: list[dict], title: str, authors: list[str], index=None) -> None:
    """The library often has translated titles ("Lśnienie"), Hardcover the original ("The Shining"): score the
    author's books against the titles of their editions in METADATA_LANGUAGE too (one request)."""
    from .lubimyczytac import author_score, score
    known = [c for c in cands if c.get("hc_id") and author_score(authors, c.get("authors") or []) >= 0.9][:25]
    if not known or _lang() == "en":
        return
    try:
        rows = gql(LANG_TITLES_Q, {"ids": [int(c["hc_id"]) for c in known], "lang": _lang()}).get("editions") or []
    except Exception as e:
        log.info("Hardcover edition titles failed: %s", e)
        return
    by_id: dict = {}
    for r in rows:
        if metasrc.clean(r.get("title")):
            by_id.setdefault(r.get("book_id"), set()).add(metasrc.clean(r["title"]))
    for c in known:
        for t in by_id.get(c["hc_id"], ()):
            s = round(score({**c, "title": t}, title, authors, index), 3)
            if s > c["score"]:
                c["score"], c["title_match"] = s, t


def _gather(queries, title, authors, index=None, stop=None) -> list[dict]:
    uniq: dict[str, dict] = {}
    for q in dict.fromkeys(x for x in queries if x):
        for c in metasrc.rank(search(q), title, authors, index):
            if c["id"] not in uniq or c["score"] > uniq[c["id"]]["score"]:
                uniq[c["id"]] = c
        if stop is not None and uniq and max(c["score"] for c in uniq.values()) >= stop:
            break
    return sorted(uniq.values(), key=lambda c: c["score"], reverse=True)


def _queries(title, authors) -> list[str]:
    from .lubimyczytac import _known_authors, _search_title
    st, known = _search_title(title), _known_authors(authors)
    return [st] + ([f"{st} {known[0]}"] if known else [])


def _with_author_books(found, title, authors, index=None) -> list[dict]:
    from .lubimyczytac import EXACT, _known_authors
    known = _known_authors(authors)
    if known and not any(c["score"] >= EXACT for c in found):
        seen = {c["id"] for c in found}
        found = found + [c for c in _gather([known[0]], title, known, index) if c["id"] not in seen]
        _translated_titles(found, title, known, index)
        found.sort(key=lambda c: c["score"], reverse=True)
    return found


def candidates(title: str, authors: list[str], query: str | None = None, index=None) -> list[dict]:
    if query:
        return _gather([query], title, authors, index)[:15]
    found = _with_author_books(_gather(_queries(title, authors), title, authors, index), title, authors, index)
    close = [c for c in found if c["score"] >= 0.45]
    return (close or found)[:15]


ISBN_Q = """query($i: String!) {
  editions(where: {_or: [{isbn_13: {_eq: $i}}, {isbn_10: {_eq: $i}}]}, limit: 1) { book { id title slug cached_contributors } }
}"""


def best_match(title, authors, isbn=None, index=None) -> dict | None:
    from .lubimyczytac import EXACT, author_score, score
    ranked = []
    digits = metasrc.isbn(isbn)
    if digits:
        rows = gql(ISBN_Q, {"i": digits}).get("editions") or []
        if rows and rows[0].get("book"):
            b = rows[0]["book"]
            c = {"id": f"hc{b['id']}", "hc_id": b["id"], "title": metasrc.clean(b.get("title")),
                 "authors": _people(b.get("cached_contributors"))[0], "url": book_url(b.get("slug"), b["id"])}
            c["score"] = round(score(c, title, authors, index), 3)
            if authors and author_score(authors, c["authors"]) >= 0.9:
                c["score"] = max(c["score"], 0.9)  # same ISBN, same author: the title may be translated
            ranked.append(c)
    ranked += _gather(_queries(title, authors), title, authors, index, stop=EXACT)
    ranked = _with_author_books(ranked, title, authors, index)
    return ranked[0] if ranked else None


BOOK_FIELDS = """id title slug description pages release_date release_year rating cached_contributors cached_tags
    image { url } book_series { position series { name } }"""
BOOK_FIELDS_MIN = "id title slug description pages release_date cached_contributors cached_tags image { url }"
EDITIONS_Q = """query($b: Int!, $lang: String!) {
  editions(where: {book_id: {_eq: $b}, language: {code2: {_eq: $lang}}}, order_by: {users_count: desc}, limit: 5) {
    title isbn_13 isbn_10 pages release_date image { url } publisher { name }
  }
}"""


def _book_query(where: str, fields: str) -> str:
    kind = "Int!" if where == "id" else "String!"
    return f"query($v: {kind}) {{ books(where: {{{where}: {{_eq: $v}}}}, limit: 1) {{ {fields} }} }}"


def _get_book(where: str, value):
    try:
        rows = gql(_book_query(where, BOOK_FIELDS), {"v": value}).get("books") or []
    except HardcoverError as e:
        if "token" in str(e) or "too many" in str(e):
            raise
        log.info("Hardcover full book query failed (%s) – retrying a simpler one", e)
        rows = gql(_book_query(where, BOOK_FIELDS_MIN), {"v": value}).get("books") or []
    return rows[0] if rows else None


def _edition(book_id) -> dict | None:
    try:
        rows = gql(EDITIONS_Q, {"b": int(book_id), "lang": _lang()}).get("editions") or []
    except Exception as e:
        log.info("Hardcover editions failed: %s", e)
        return None
    rows.sort(key=lambda e: (not _image(e.get("image")), not (e.get("isbn_13") or e.get("isbn_10"))))
    return rows[0] if rows else None


def parse_book(b: dict, ed: dict | None = None) -> dict:
    authors, translator = _people(b.get("cached_contributors"))
    series, index = _series(b.get("book_series"))
    meta = {
        "title": metasrc.clean(b.get("title")), "authors": authors,
        "description": (b.get("description") or "").strip(), "publisher": None,
        "series": series, "series_index": index, "series_url": None, "translator": translator,
        "rating": metasrc.rating10(b.get("rating")), "isbn": None, "tags": _tags(b.get("cached_tags")),
        "language": None, "pages": b.get("pages"),
        "published": b.get("release_date") or (str(b["release_year"]) if b.get("release_year") else None),
        "cover_url": _image(b.get("image")), "lc_url": book_url(b.get("slug"), b.get("id")), "source": "hardcover",
        "original_title": metasrc.clean(b.get("title")),
    }
    if ed:
        meta.update({"title": metasrc.clean(ed.get("title")) or meta["title"], "language": _lang(),
                     "cover_url": _image(ed.get("image")) or meta["cover_url"],
                     "isbn": metasrc.isbn(ed.get("isbn_13"), ed.get("isbn_10")),
                     "publisher": metasrc.clean((ed.get("publisher") or {}).get("name")) or None,
                     "pages": ed.get("pages") or meta["pages"], "published": ed.get("release_date") or meta["published"]})
    return meta


def fetch_book(url_or_id) -> dict:
    s = str(url_or_id)
    m = re.search(r"hardcover\.app/books/([^/?#]+)", s)
    b = _get_book("id", int(s)) if s.isdigit() else _get_book("slug", m.group(1) if m else s)
    if not b:
        raise HardcoverError("book not found on Hardcover")
    return parse_book(b, _edition(b["id"]))


def match(title, authors, isbn=None, min_score=None, index=None) -> dict | None:
    min_score = config.LC_MIN_SCORE if min_score is None else min_score
    best = best_match(title, authors, isbn, index)
    if not best or best["score"] < min_score:
        return None
    details = fetch_book(best.get("hc_id") or best["url"])
    titles = {details.get("original_title"), best.get("title"), best.get("title_match")}
    if metasrc.verify_any(details, titles, title, authors, isbn, index) < min_score:
        return None
    return details


COVERS_Q = """query($b: Int!) {
  editions(where: {book_id: {_eq: $b}, image_id: {_is_null: false}}, order_by: {users_count: desc}, limit: 30) {
    title release_date image { url } language { code2 } publisher { name }
  }
}"""


def cover_candidates(title: str, authors: list[str], query: str | None = None, index=None) -> list[dict]:
    found = candidates(title, authors, query, index)
    out, seen = [], set()

    def add(c):
        if c.get("cover_url") and c["cover_url"] not in seen:
            seen.add(c["cover_url"])
            out.append(c)
    best = found[0] if found and (query or found[0].get("score", 0) >= 0.7) else None
    if best and best.get("hc_id"):
        try:
            eds = gql(COVERS_Q, {"b": int(best["hc_id"])}).get("editions") or []
        except Exception as e:
            log.info("Hardcover edition covers failed: %s", e)
            eds = []
        eds.sort(key=lambda e: 0 if (e.get("language") or {}).get("code2") == _lang() else 1)
        for e in eds:
            lang = ((e.get("language") or {}).get("code2") or "").upper()
            add({"source": "hardcover", "label": LABEL, "title": metasrc.clean(e.get("title")) or best["title"],
                 "authors": best["authors"], "cover_url": _image(e.get("image")), "url": best["url"],
                 "year": " · ".join(v for v in ((e.get("release_date") or "")[:4], (e.get("publisher") or {}).get("name"), lang) if v)})
    for c in found:
        add({"source": "hardcover", "label": LABEL, "title": c["title"], "authors": c["authors"],
             "cover_url": c.get("cover_url"), "url": c["url"], "year": str(c["year"]) if c.get("year") else None})
    return out[:16]
