"""Pen names: "Stephen King" also published as "Richard Bachman" and "John Swithen".

Found automatically (Wikidata's "pseudonym" property and the author's bio: "publikował pod
pseudonimem Richard Bachman, raz jako John Swithen"), or set by hand – a hand-made list is never
overwritten. Books published under a pen name show up on the real author's page too; nothing in
the library or the files is renamed.
"""
from __future__ import annotations

import json
import logging
import re
import time
import unicodedata

from . import db

log = logging.getLogger("bookhoard.pseudonyms")

NAME = r"(?:(?:[A-ZĄĆĘŁŃÓŚŹŻ]\.\s?){1,3}(?=\s?[A-ZĄĆĘŁŃÓŚŹŻ])|[A-ZĄĆĘŁŃÓŚŹŻ][\w'’\-]*\.?|(?:de|van|von|der|di|da|du|la|le)\b)"
FULL_NAME = re.compile(rf"\b{NAME}(?:\s+{NAME}){{1,3}}")
TRIGGER = re.compile(r"pseudonim|pen[ -]names?|pseudonyms?|nom de plume", re.I)
STOP = {"W", "Pod", "Jako", "Raz", "Oraz", "Także", "Również", "Jego", "Jej", "Under", "As", "The", "Also",
        "Of", "And", "In", "Prawdziwe", "Właściwie", "Nazwisko", "Imię"}


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").casefold().replace("ł", "l")
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in s if not unicodedata.combining(c))).strip()


def from_bio(bio: str | None, own_name: str) -> list[str]:
    """Names right after "pseudonim(em/ami)" / "pen name" in a bio, up to the end of that sentence."""
    out: list[str] = []
    own = fold(own_name)
    for m in TRIGGER.finditer(bio or ""):
        rest = bio[m.end():]
        end = re.search(r"(?<!\b[A-Z])\.(\s|$)|\n", rest)  # sentence end, but not after an initial
        rest = rest[: end.start() if end else 200][:200]
        for nm in FULL_NAME.finditer(rest):
            words = nm.group(0).split()
            while words and words[0] in STOP:
                words = words[1:]
            name = " ".join(words).strip(" ,.;:")
            if len(name.split()) >= 2 and fold(name) != own and name not in out:
                out.append(name)
    return out


def _load(raw) -> list[str]:
    try:
        v = json.loads(raw or "[]")
        return [str(x) for x in v if str(x).strip()] if isinstance(v, list) else []
    except ValueError:
        return []


def of(name: str) -> list[str]:
    rows = db.query("SELECT pseudonyms FROM authors WHERE name = ?", (name,))
    return _load(rows[0]["pseudonyms"]) if rows else []


def real_authors(pen_name: str) -> list[str]:
    """Authors in the database who list `pen_name` as one of their pseudonyms."""
    f = fold(pen_name)
    return [r["name"] for r in db.query("SELECT name, pseudonyms FROM authors WHERE pseudonyms IS NOT NULL "
                                        "AND pseudonyms != '[]'")
            if any(fold(p) == f for p in _load(r["pseudonyms"]))]


def _store(name: str, names: list[str], manual: bool) -> None:
    from . import authors
    a = authors.ensure(name)
    clean: list[str] = []
    for n in names:
        n = re.sub(r"\s+", " ", n or "").strip(" ,;")
        if n and fold(n) != fold(name) and fold(n) not in {fold(x) for x in clean}:
            clean.append(n)
    db.execute("UPDATE authors SET pseudonyms = ?, pseudonyms_manual = ?, pseudonyms_checked = ? WHERE id = ?",
               (json.dumps(clean, ensure_ascii=False), 1 if manual else 0, time.time(), a["id"]))


def set_manual(name: str, names: list[str]) -> list[str]:
    _store(name, names, manual=True)
    return of(name)


def lookup(name: str, force: bool = False) -> list[str]:
    """Look the pen names up once (Wikidata + bio); a hand-made list is left alone."""
    from . import authors, portraits
    a = authors.ensure(name)
    if a.get("pseudonyms_manual") or (a.get("pseudonyms_checked") and not force):
        return _load(a.get("pseudonyms"))
    found = from_bio(a.get("bio"), name)
    try:
        wd = portraits.wikidata(name)
        found = (wd or {}).get("pseudonyms", []) + found
    except Exception as e:
        log.info("Wikidata pseudonym lookup failed for %s: %s", name, e)
        if not found:
            return _load(a.get("pseudonyms"))  # try again another time
    _store(name, found, manual=False)
    return of(name)
