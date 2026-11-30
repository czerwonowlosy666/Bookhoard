"""Books by an author that aren't in the library yet (from lubimyczytac's search), cached for a week."""
from __future__ import annotations

import json
import re
import time
import unicodedata

from . import db, lubimyczytac
from .config import config

CACHE_DAYS = 7
FORMAT = 2  # 2: every search page is read (before only the first one was)
LANG_CHECKS = 30  # at most this many book pages are opened per visit to learn their language

PL_CHARS = set("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")
PL_WORDS = {"w", "we", "z", "ze", "na", "do", "o", "od", "nie", "się", "za", "po", "oraz", "czyli", "część",
            "tom", "kontra", "dla", "jak", "przez", "pod", "nad", "bez", "przy", "czy", "ku", "albo", "lub",
            "oto", "jest", "są", "co", "ten", "ta", "to"}
FOREIGN_WORDS = {
    "the", "of", "and", "an", "for", "with", "from", "vs", "volume", "vol", "edition", "omnibus", "companion",
    "book", "books", "chronicles", "tales", "complete", "collection", "your", "his", "her", "our",
    "le", "la", "les", "des", "du", "et", "une", "un", "tome", "der", "die", "das", "und", "ein", "eine",
    "el", "los", "las", "del", "y", "il", "di", "della",
}
TOM = re.compile(r"^(.*?)\s*\(tom\s*([\d.,]+)(?:\s*-\s*([\d.,]+))?\)\s*$", re.I)


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").casefold().replace("ł", "l")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _table() -> None:
    db.execute("CREATE TABLE IF NOT EXISTS author_books (name TEXT PRIMARY KEY, books TEXT, fetched_at REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS lc_language (url TEXT PRIMARY KEY, lang TEXT, checked_at REAL)")


def title_language(title: str) -> str | None:
    """"pl", "foreign", or None when the title alone doesn't tell (then the book page is checked)."""
    low = (title or "").lower()
    if "przekład" in low or "wydanie angielskie" in low or "english edition" in low:
        return "foreign"  # "… przekład francuski": a translation listed under the Polish title
    if any(c in PL_CHARS for c in title or ""):
        return "pl"
    words = re.findall(r"[^\W\d_]+", low)
    if any(w in FOREIGN_WORDS for w in words) or "'s " in low or "’s " in low:
        return "foreign"
    if any(w in PL_WORDS for w in words) or re.search(r"(^|\s)i(\s|$)", title or ""):  # lowercase "i" = Polish "and"
        return "pl"
    return None


def _language(url: str, budget: list[int]) -> str | None:
    rows = db.query("SELECT lang FROM lc_language WHERE url = ?", (url,))
    if rows:
        return rows[0]["lang"]
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    try:
        lang = lubimyczytac.book_language(url)
    except Exception:
        return None
    db.execute("INSERT OR REPLACE INTO lc_language (url, lang, checked_at) VALUES (?, ?, ?)", (url, lang or "", time.time()))
    return lang


def is_polish(book: dict, budget: list[int]) -> bool:
    guess = title_language(book.get("title") or "")
    if guess:
        return guess == "pl"
    lang = _language(book["url"], budget)
    return not lang or lang == "pl"  # unknown → keep


def _load(raw):
    try:
        d = json.loads(raw or "")
    except ValueError:
        return None
    return d.get("books") if isinstance(d, dict) and d.get("v") == FORMAT else None


def books(name: str, refresh: bool = False) -> list[dict] | None:
    _table()
    rows = db.query("SELECT * FROM author_books WHERE name = ?", (name,))
    cached = _load(rows[0]["books"]) if rows else None
    if cached is not None and not refresh and time.time() - (rows[0]["fetched_at"] or 0) < CACHE_DAYS * 86400:
        return cached
    try:
        found = lubimyczytac.search_author_books(name)
    except Exception:
        return cached
    out = []
    for c in found:
        series = idx = None
        m = TOM.match(c.get("series") or "")
        if m:
            series = m.group(1).strip()
            if not m.group(3):
                try:
                    idx = float(m.group(2).replace(",", "."))
                except ValueError:
                    pass
        out.append({"title": c["title"], "authors": c["authors"], "url": c["url"], "cover_url": c["cover_url"],
                    "series": series, "index": idx, "omnibus": bool(m and m.group(3)), "rating": c.get("rating")})
    db.execute("INSERT INTO author_books (name, books, fetched_at) VALUES (?, ?, ?) ON CONFLICT(name) DO UPDATE "
               "SET books = excluded.books, fetched_at = excluded.fetched_at",
               (name, json.dumps({"v": FORMAT, "books": out}, ensure_ascii=False), time.time()))
    return out


def missing(name: str, refresh: bool = False) -> dict:
    if not config.SHOW_MISSING_AUTHOR_BOOKS:
        return {"enabled": False}
    from . import pseudonyms
    pens = [db.display_name(p) for p in pseudonyms.of(name)]
    found = books(name, refresh)
    for pen in pens:  # books published under a pen name count as this author's too
        extra = books(pen, refresh)
        if extra:
            found = (found or []) + [{**b, "pseudonym": pen} for b in extra]
    if not found:
        return {"enabled": True, "available": False,
                "reason": "lubimyczytac didn't answer – try again later." if found is None
                else "lubimyczytac lists no books by this author."}
    mine = [b for n in [name] + pens for b in db.search_books(author=n, limit=2000)[0]]
    titles = {_fold(b["title"]) for b in mine}
    in_series = {(_fold(b["series"]), float(b["series_index"])) for b in mine if b.get("series") and b.get("series_index") is not None}
    seen, out, skipped = set(), [], 0
    budget = [LANG_CHECKS]
    for b in found:
        if b.get("omnibus"):
            continue  # "tom 1-3" collections
        ft = _fold(b["title"])
        if not ft or ft in seen:
            continue  # another edition of the same book
        seen.add(ft)
        owned = ft in titles or any(min(len(ft), len(t)) >= 8 and (ft in t or t in ft) for t in titles) or \
            (b.get("series") and b.get("index") is not None and (_fold(b["series"]), b["index"]) in in_series)
        if owned:
            continue
        if config.MISSING_POLISH_ONLY and not is_polish(b, budget):
            skipped += 1
            continue
        out.append(b)
    total = len(seen) - skipped
    return {"enabled": True, "available": True, "missing": out, "total": total, "owned": total - len(out),
            "other_languages": skipped}
