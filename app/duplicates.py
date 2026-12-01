"""Find books that are probably the same: same file, same ISBN, or same title and author.

Bookhoard already joins formats of one book automatically when title and authors agree exactly;
this finds the rest (e.g. "Wiedźmin. Ostatnie życzenie" vs "Ostatnie życzenie", or the same ISBN
under two titles) and lets you merge them or mark them as different books.
"""
from __future__ import annotations

import re
import unicodedata
from itertools import combinations

from . import db, lubimyczytac


def init() -> None:
    db.execute("CREATE TABLE IF NOT EXISTS duplicates_ignored (a INTEGER NOT NULL, b INTEGER NOT NULL, PRIMARY KEY (a, b))")


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").casefold()).replace("ł", "l")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _surnames(authors: list[str]) -> set[str]:
    out = set()
    for a in authors or []:
        parts = _fold(a.split(",")[0] if "," in a else a).split()
        if parts:
            out.add(parts[0] if "," in a else parts[-1])
    return out


def _title_variants(title: str) -> set[str]:
    t = _fold(title)
    out = {t}
    for sep in (r"\.\s", r":\s", r"\s[-–—]\s"):  # "Cykl. Tytuł", "Tytuł: podtytuł"
        parts = re.split(sep, title or "", maxsplit=1)
        if len(parts) == 2:
            out |= {_fold(parts[0]), _fold(parts[1])}
    return {x for x in out if len(x) >= 4}


def find() -> list[dict]:
    books = [dict(r) for r in db.query("SELECT id, title, authors, isbn, md5, series, series_index FROM books")]
    import json
    for b in books:
        b["authors"] = json.loads(b["authors"] or "[]")
    ignored = {(r[0], r[1]) for r in db.query("SELECT a, b FROM duplicates_ignored")}
    reasons: dict[tuple[int, int], str] = {}

    def pair(a: int, b: int, why: str) -> None:
        k = (min(a, b), max(a, b))
        if a != b and k not in ignored and k not in reasons:
            reasons[k] = why

    by_md5: dict[str, list[int]] = {}
    for r in db.query("SELECT book_id, md5 FROM book_files WHERE md5 IS NOT NULL"):
        by_md5.setdefault(r["md5"], []).append(r["book_id"])
    for ids in by_md5.values():
        for a, b in combinations(sorted(set(ids)), 2):
            pair(a, b, "same file")
    by_isbn: dict[str, list[int]] = {}
    for b in books:
        i = re.sub(r"[^0-9X]", "", (b.get("isbn") or "").upper())
        if len(i) in (10, 13):
            by_isbn.setdefault(i, []).append(b["id"])
    for ids in by_isbn.values():
        for a, b in combinations(ids, 2):
            pair(a, b, "same ISBN")
    by_title: dict[str, list[dict]] = {}
    for b in books:
        for v in _title_variants(b["title"]):
            by_title.setdefault(v, []).append(b)
    for group in by_title.values():
        if len(group) > 30:  # a very common title fragment
            continue
        for x, y in combinations(group, 2):
            if x["id"] == y["id"] or lubimyczytac.author_score(x["authors"], y["authors"]) < 0.9:
                continue
            if x.get("series") and y.get("series") and x.get("series_index") not in (None, y.get("series_index")) \
                    and y.get("series_index") is not None:
                continue  # different volumes of one cycle
            pair(x["id"], y["id"], "same title and author")
    # join pairs into groups
    parent: dict[int, int] = {}

    def root(i: int) -> int:
        while parent.get(i, i) != i:
            i = parent[i]
        return i

    for a, b in reasons:
        parent[root(a)] = root(b)
    groups: dict[int, list[int]] = {}
    for a, b in reasons:
        for i in (a, b):
            groups.setdefault(root(i), [])
            if i not in groups[root(i)]:
                groups[root(i)].append(i)
    out = []
    for ids in groups.values():
        items = []
        for i in sorted(ids):
            b = db.get_book(i)
            if b:
                files = db.list_files(i)
                items.append({"id": i, "title": b["title"], "authors": b["authors"], "series": b.get("series"),
                              "series_index": b.get("series_index"), "cover": b.get("cover"), "isbn": b.get("isbn"),
                              "formats": [f["format"] for f in files], "lc_url": b.get("lc_url")})
        why = sorted({reasons[k] for k in reasons if k[0] in ids and k[1] in ids})
        if len(items) > 1:
            out.append({"books": items, "reasons": why})
    out.sort(key=lambda g: g["books"][0]["title"].casefold())
    return out


def ignore(ids: list[int]) -> None:
    for a, b in combinations(sorted(set(ids)), 2):
        db.execute("INSERT OR IGNORE INTO duplicates_ignored (a, b) VALUES (?, ?)", (a, b))
