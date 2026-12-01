"""Importing files into the library, applying metadata, and the ingest-folder watcher."""
import hashlib
import logging
import os
import re
import collections
import shutil
import threading
import time
import unicodedata
from pathlib import Path

from . import db, ebookmeta
from .config import config

log = logging.getLogger("bookhoard.library")
_import_lock = threading.Lock()


def safe_name(s: str, maxlen: int = 80) -> str:
    s = unicodedata.normalize("NFC", s or "").strip()
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s[:maxlen].rstrip(" .")) or "Unknown"


def sort_title(title: str) -> str:
    return re.sub(r"^(the|a|an)\s+", "", (title or "").strip(), flags=re.I)


def md5sum(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_format(path: Path) -> str:
    """'x.kepub.epub' → 'kepub' (Kobo's convention); otherwise the extension."""
    name = path.name.lower()
    if name.endswith(".kepub.epub") or name.endswith(".kepub"):
        return "kepub"
    return path.suffix.lower().lstrip(".")


def file_suffix(fmt: str) -> str:
    return ".kepub.epub" if fmt == "kepub" else f".{fmt}"


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("ł", "l")
    s = re.sub(r"\((kepub|epub|mobi|azw3|pdf)\)|\[(kepub|epub)\]", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def book_key(title: str, authors: list[str]) -> str:
    """Identity used to decide that two files are the same book in different formats."""
    names = sorted(_norm(" ".join(sorted(_norm_word(a)))) for a in authors or [] if a)
    return _norm(title) + "|" + ",".join(names)


def _norm_word(author: str) -> list[str]:
    # "Lem, Stanisław" and "Stanisław Lem" → same set of words
    return [w for w in re.split(r"[\s,]+", unicodedata.normalize("NFKD", author.lower())) if w]


def _names_agree(paths_a: list[str], paths_b: list[str]) -> bool:
    """False only when file names clearly belong to different books (guards against merging
    books whose metadata is wrong)."""
    from .repair import identity_from_path, _same_identity
    ia = [i for i in (identity_from_path(p) for p in paths_a) if i]
    ib = [i for i in (identity_from_path(p) for p in paths_b) if i]
    if not ia or not ib:
        return True
    return any(_same_identity(x, y) for x in ia for y in ib)


def _name_parts(name: str) -> tuple[str, list[str]]:
    """'John R. R. Tolkien' → ('tolkien', ['j', 'r', 'r'])  (surname, given-name initials)."""
    from .db import display_name
    words = [w for w in re.split(r"[\s.]+", _strip(display_name(name)).lower()) if w]
    if not words:
        return "", []
    return words[-1], [w[0] for w in words[:-1]]


def _strip(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).replace("ł", "l").replace("Ł", "L")


def same_author(a: str, b: str) -> bool:
    """Same person written differently: 'John Ronald Reuel Tolkien' ~ 'Tolkien, John R. R.'"""
    sa, ia = _name_parts(a)
    sb, ib = _name_parts(b)
    if not sa or sa != sb:
        return False
    if not ia or not ib:
        return True  # only a surname on one side
    n = min(len(ia), len(ib))
    return ia[:n] == ib[:n]


def authors_compatible(a: list[str], b: list[str]) -> bool:
    if not a or not b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return all(any(same_author(x, y) for y in longer) for x in shorter)


def _title_key(title: str) -> str:
    return _norm(title)


def _given(name: str) -> tuple[str, list[str]]:
    from .db import display_name
    words = [w for w in re.split(r"[\s.]+", _strip(display_name(name)).lower()) if w]
    return (words[-1], words[:-1]) if words else ("", [])


def abbreviates(short: str, full: str) -> bool:
    """'John R. R. Tolkien' abbreviates 'John Ronald Reuel Tolkien' (same surname, initials match)."""
    ss, gs = _given(short)
    sf, gf = _given(full)
    if not ss or ss != sf or not gs or len(gs) != len(gf) or gs == gf:
        return False
    return all(a == b or (len(a) == 1 and b.startswith(a)) for a, b in zip(gs, gf))


def unify_author_variants() -> int:
    """Rename abbreviated author names to the fuller spelling of the same person."""
    names = [n for n, _ in db.facet("authors")]
    renamed = 0
    for short in names:
        fuller = [f for f in names if f != short and abbreviates(short, f)]
        if len(fuller) != 1:  # none, or ambiguous (two different full names) – leave it
            continue
        full = fuller[0]
        for r in db.query("SELECT id, authors FROM books WHERE EXISTS "
                          "(SELECT 1 FROM json_each(books.authors) WHERE value = ?)", (short,)):
            b = db.book_to_dict(r)
            db.update_book(b["id"], {"authors": [full if a == short else a for a in b["authors"]]})
        prof = db.query("SELECT id FROM authors WHERE name = ?", (short,))
        if prof:
            if db.query("SELECT 1 FROM authors WHERE name = ?", (full,)):
                db.execute("DELETE FROM authors WHERE name = ?", (short,))
            else:
                db.execute("UPDATE authors SET name = ? WHERE name = ?", (full, short))
        renamed += 1
        log.info("author '%s' → '%s'", short, full)
    return renamed


def find_book_for(title: str, authors: list[str], fmt: str, rel_path: str | None = None) -> int | None:
    """An existing book with the same title and (compatible) authors that lacks this format."""
    key = _title_key(title)
    if not key:
        return None
    for r in db.query("SELECT id, title, authors, formats FROM books"):
        b = db.book_to_dict(r)
        if _title_key(b["title"]) != key or fmt in (b.get("formats") or "").split(","):
            continue
        if not authors_compatible(authors, b["authors"]):
            continue
        if rel_path and not _names_agree([rel_path], [f["file_path"] for f in db.list_files(b["id"])]):
            continue
        return b["id"]
    return None


def _target_path(meta: dict, fmt: str, folder: Path | None = None) -> Path:
    author = safe_name(meta["authors"][0] if meta.get("authors") else "Unknown author")
    title = safe_name(meta.get("title") or "Untitled")
    folder = folder or (config.LIBRARY_DIR / author / title)
    suffix = file_suffix(fmt)
    target = folder / f"{title} - {author}{suffix}"
    n = 2
    while target.exists():
        target = folder / f"{title} - {author} ({n}){suffix}"
        n += 1
    return target


def cover_file(book_id: int) -> Path:
    return config.COVERS_DIR / f"{book_id}.jpg"


def set_cover(book_id: int, data: bytes, embed: bool | None = None) -> dict:
    """Save a cover image for a book; returns the fields to store (cover + its colour).

    embed: also write it into the book's EPUB/KEPUB files (default: the WRITE_COVER_TO_FILES setting).
    The result carries "_embed": {"written": n, "kept": m} when embedding was attempted."""
    path = cover_file(book_id)
    if not ebookmeta.save_cover(data, path):
        return {}
    fields = {"cover": f"{book_id}.jpg", "cover_color": ebookmeta.dominant_color(path)}
    if config.WRITE_COVER_TO_FILES if embed is None else embed:
        fields["_embed"] = embed_cover(book_id, data)
    return fields


def embed_cover(book_id: int, data: bytes, force: bool = False) -> dict:
    """Write a cover image into every EPUB/KEPUB of a book.

    A file whose own cover is noticeably sharper than the new image keeps it ("kept"), unless
    force=True – so a 352×500 cover never replaces a 1600 px one by accident.
    The file's MD5 stays recorded as the original download's, so duplicate detection and
    Shelfmark/Anna's Archive matching keep working."""
    from .covers import image_size
    new_size = image_size(data) or (0, 0)
    written = kept = 0
    for f in db.list_files(book_id):
        if f["format"] not in ("epub", "kepub"):
            continue
        p = config.LIBRARY_DIR / f["file_path"]
        try:
            if not force:
                old = ebookmeta.extract_cover(p)
                old_size = image_size(old) if old else None
                if old_size and old_size[1] > new_size[1] * 1.15:
                    kept += 1
                    continue
            ebookmeta.write_epub_cover(p, data)
            db.execute("UPDATE book_files SET size = ? WHERE id = ?", (p.stat().st_size, f["id"]))
            written += 1
        except Exception as e:
            log.warning("could not put the cover into %s: %s", p, e)
    if written:
        db.sync_primary(book_id)
    return {"written": written, "kept": kept}


def upgrade_cover_url(book: dict, url: str | None) -> bytes | None:
    """HIRES_COVERS: compare the given cover with Google Books / Open Library for the same ISBN
    and return the image with the most pixels (None if nothing could be downloaded)."""
    from . import covers
    urls = [url] if url else []
    if config.HIRES_COVERS:
        urls += covers.by_isbn(book)
    data, _ = covers.best_image(urls)
    return data


def download_cover(book_id: int, url: str, embed: bool | None = None, upgrade: bool = False,
                   book: dict | None = None) -> dict:
    """Download a cover image (e.g. from lubimyczytac) for a book. Returns fields to store, {} on failure.

    upgrade: also look for a sharper scan of the same edition (by ISBN) and keep the biggest."""
    from . import http
    if upgrade and config.HIRES_COVERS:
        data = upgrade_cover_url(book or db.get_book(book_id) or {}, url)
        if data:
            return set_cover(book_id, data, embed)
    try:
        r = http.get(url, timeout=25, headers={
            "Referer": "https://lubimyczytac.pl/",
            "Accept": "image/avif,image/webp,image/jpeg,image/png,image/*;q=0.8",
        })
    except Exception as e:
        log.warning("cover download failed for book %s (%s): %s", book_id, url, e)
        return {}
    ctype = r.headers.get("content-type", "")
    if "image" not in ctype and not r.content[:4] in (b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"\x89PNG", b"RIFF"):
        log.warning("cover for book %s is not an image (%s, %s bytes)", book_id, ctype, len(r.content))
        return {}
    fields = set_cover(book_id, r.content, embed)
    if not fields:
        log.warning("cover for book %s could not be read as an image", book_id)
    return fields


def backfill_cover_colors() -> int:
    n = 0
    for r in db.query("SELECT id FROM books WHERE cover IS NOT NULL AND cover_color IS NULL"):
        path = cover_file(r[0])
        if path.exists():
            db.update_book(r[0], {"cover_color": ebookmeta.dominant_color(path) or ""})
            n += 1
    return n


def import_file(src: Path, move: bool = True, md5: str | None = None,
                extra_meta: dict | None = None) -> int | None:
    """Import one e-book file. Returns the book id it now belongs to.

    A file whose book is already in the library in another format (same title + authors)
    is attached to that book as an extra format instead of becoming a second entry.
    """
    fmt = file_format(src)
    if fmt not in config.ALLOWED_FORMATS:
        log.info("skipping unsupported file %s", src)
        return None
    attached = False
    with _import_lock:
        digest = md5 or md5sum(src)
        dup = db.has_md5(digest)
        if dup:
            log.info("duplicate %s (book %s)", src.name, dup)
            if move:
                src.unlink(missing_ok=True)
            return dup

        meta = ebookmeta.read_metadata(src)
        if extra_meta:  # e.g. title/author from Anna's Archive when the file has none
            for k, v in extra_meta.items():
                if v and not meta.get(k):
                    meta[k] = v

        existing = find_book_for(meta.get("title", ""), meta.get("authors", []), fmt, src.name)
        if existing:
            book = db.get_book(existing)
            folder = (config.LIBRARY_DIR / book["file_path"]).parent
            target = _target_path(book, fmt, folder)
        else:
            target = _target_path(meta, fmt)
        target.parent.mkdir(parents=True, exist_ok=True)
        (shutil.move if move else shutil.copy2)(str(src), str(target))
        rel = str(target.relative_to(config.LIBRARY_DIR))

        if existing:
            db.add_file(existing, rel, fmt, target.stat().st_size, digest)
            book_id, attached = existing, True
            log.info("added %s to book %s as an extra format", target.name, book_id)
        else:
            book_id = db.insert_book({
                **meta,
                "sort_title": sort_title(meta.get("title", "")),
                "file_path": rel, "format": fmt, "size": target.stat().st_size, "md5": digest,
            })
            cover = ebookmeta.extract_cover(target)
            if cover:
                db.update_book(book_id, set_cover(book_id, cover))
            log.info("imported %s as book %s", target.name, book_id)

    if attached:
        write_back(db.get_book(book_id))  # give the new file the book's (matched) metadata
    elif config.LC_AUTO_METADATA:
        threading.Thread(target=auto_match, args=(book_id,), daemon=True).start()
    if fmt == "epub" and config.AUTO_KEPUB:
        from . import kepub
        kepub.enqueue([book_id])  # converted by the background loop (after the metadata match)
    return book_id


# ------------------------------------------------------------------ merging formats

def _keeper_rank(b: dict) -> tuple:
    status = {"matched": 0, "manual": 1}.get(b.get("meta_status"), 2)
    filled = sum(1 for k in ("description", "series", "isbn", "publisher", "cover", "lc_url") if b.get(k))
    return (status, -filled, b["added_at"])


def merge_books(keeper_id: int, other_id: int) -> None:
    """Move all files, shelves and missing metadata of `other` into `keeper`, then drop `other`."""
    keeper, other = db.get_book(keeper_id), db.get_book(other_id)
    if not keeper or not other or keeper_id == other_id:
        return
    fill = {}
    for k in ("description", "series", "series_index", "publisher", "published", "language", "isbn",
              "rating", "pages", "translator", "lc_url"):
        if not keeper.get(k) and other.get(k):
            fill[k] = other[k]
    tags = list(dict.fromkeys((keeper.get("tags") or []) + (other.get("tags") or [])))
    if tags != (keeper.get("tags") or []):
        fill["tags"] = tags
    if not keeper.get("cover") and other.get("cover") and cover_file(other_id).exists():
        shutil.move(str(cover_file(other_id)), str(cover_file(keeper_id)))
        fill["cover"] = f"{keeper_id}.jpg"
        fill["cover_color"] = other.get("cover_color")
    with db._lock:
        c = db.conn()
        c.execute("UPDATE book_files SET book_id = ? WHERE book_id = ?", (keeper_id, other_id))
        c.execute("INSERT OR IGNORE INTO shelf_books (shelf_id, book_id, position, added_at) "
                  "SELECT shelf_id, ?, position, added_at FROM shelf_books WHERE book_id = ?",
                  (keeper_id, other_id))
        c.execute("UPDATE downloads SET book_id = ? WHERE book_id = ?", (keeper_id, other_id))
        for t in ("file_digests",):  # KOReader still finds the book by the merged files
            c.execute(f"UPDATE {t} SET book_id = ? WHERE book_id = ?", (keeper_id, other_id))
        # reading progress: keep the further one per user
        c.execute("INSERT OR IGNORE INTO reading (user_id, book_id, percentage, device, source, updated_at, started_at, "
                  "finished_at) SELECT user_id, ?, percentage, device, source, updated_at, started_at, finished_at "
                  "FROM reading WHERE book_id = ?", (keeper_id, other_id))
        c.execute("UPDATE reading_events SET book_id = ? WHERE book_id = ?", (keeper_id, other_id))
        # own status / stars / note: the kept book's win, the merged one's fill the gaps
        c.execute("INSERT OR IGNORE INTO user_books (user_id, book_id, status, rating, note, updated_at) "
                  "SELECT user_id, ?, status, rating, note, updated_at FROM user_books WHERE book_id = ?", (keeper_id, other_id))
        c.execute("DELETE FROM books WHERE id = ?", (other_id,))
        c.commit()
    cover_file(other_id).unlink(missing_ok=True)
    if fill:
        db.update_book(keeper_id, fill)
    db.sync_primary(keeper_id)


def merge_duplicates() -> int:
    """Merge books that are the same title+authors in different formats. Returns merges done."""
    groups: dict[str, list[dict]] = {}
    for r in db.query("SELECT * FROM books"):
        b = db.book_to_dict(r)
        key = _title_key(b["title"])
        if key:
            groups.setdefault(key, []).append(b)
    merged = 0
    for books in groups.values():
        if len(books) < 2:
            continue
        books.sort(key=_keeper_rank)
        keepers: list[dict] = []
        for b in books:
            fmts = set((b.get("formats") or b["format"]).split(","))
            paths = [f["file_path"] for f in db.list_files(b["id"])]
            target = next((k for k in keepers if not (k["_fmts"] & fmts)
                           and authors_compatible(b["authors"], k["authors"])
                           and _names_agree(paths, [f["file_path"] for f in db.list_files(k["id"])])), None)
            if target is None:  # same format twice = genuinely different editions – keep both
                b["_fmts"] = fmts
                keepers.append(b)
                continue
            merge_books(target["id"], b["id"])
            target["_fmts"] |= fmts
            merged += 1
            log.info("merged book %s into %s (%s)", b["id"], target["id"], ",".join(sorted(fmts)))
    return merged


def auto_match(book_id: int) -> None:
    from . import providers
    book = db.get_book(book_id)
    if not book:
        return
    try:
        details = providers.match(book["title"], book["authors"], book.get("isbn"), index=book.get("series_index"))
    except Exception as e:  # network trouble shouldn't break imports
        log.warning("metadata lookup failed for %s: %s", book_id, e)
        return
    if details:
        apply_metadata(book_id, details, status="matched")
    else:
        db.update_book(book_id, {"meta_status": "nomatch"})


def apply_metadata(book_id: int, meta: dict, status: str = "manual",
                   fields: list[str] | None = None) -> dict | None:
    """Apply metadata (from lubimyczytac or a manual edit) to a book, including cover + file."""
    book = db.get_book(book_id)
    if not book:
        return None
    allowed = ["title", "authors", "series", "series_index", "description", "publisher",
               "published", "language", "isbn", "tags", "rating", "pages", "translator", "lc_url"]
    if fields:
        fields = list(fields) + (["series_index"] if "series" in fields else [])  # series = name + volume
        allowed = [f for f in allowed if f in fields or f == "lc_url"]
    update = {k: meta[k] for k in allowed if k in meta and meta[k] not in (None, "", [])}
    if "series" in update and meta.get("series_index") is None:
        update["series_index"] = None  # another cycle: the old volume number doesn't belong to it
    if "tags" in allowed and "tags" in meta:
        # a match replaces ALL tags – none of the old ones are kept, even if the new edition has none
        update["tags"] = list(meta.get("tags") or [])
    if "tags" in update:
        from .genres import blocked
        bl = blocked()
        update["tags"] = db.canonical_tags([t for t in update["tags"] if (t or "").strip().lower() not in bl])
    if "title" in update:
        update["sort_title"] = sort_title(update["title"])
    update["meta_status"] = status

    cover_url = meta.get("cover_url")
    if cover_url and (not fields or "cover" in fields):
        current = db.get_book(book_id) or {}
        update.update(download_cover(book_id, cover_url, upgrade=True, book={**current, **update}))

    db.update_book(book_id, update)
    if meta.get("author_urls"):
        from . import authors
        for name, url in meta["author_urls"].items():
            authors.remember_url(name, url)
    book = db.get_book(book_id)
    write_back(book)
    return book


def write_back(book: dict) -> None:
    """Embed metadata in the EPUB so KOReader shows the same title/author/series."""
    if not config.WRITE_EPUB_METADATA or not book:
        return
    for f in db.list_files(book["id"]):
        if f["format"] not in ("epub", "kepub"):
            continue
        path = config.LIBRARY_DIR / f["file_path"]
        try:
            ebookmeta.write_epub(path, book)
            db.execute("UPDATE book_files SET size = ? WHERE id = ?", (path.stat().st_size, f["id"]))
        except Exception as e:
            log.warning("could not write metadata into %s: %s", path, e)
    db.sync_primary(book["id"])


def delete_book(book_id: int, delete_file: bool = True) -> None:
    book = db.get_book(book_id)
    if not book:
        return
    if delete_file:
        for f in db.list_files(book_id):
            _remove_from_disk(config.LIBRARY_DIR / f["file_path"])
    cover_file(book_id).unlink(missing_ok=True)
    db.delete_book(book_id)


def _remove_from_disk(path: Path) -> None:
    path.unlink(missing_ok=True)
    for parent in (path.parent, path.parent.parent):  # tidy up empty author/title folders
        try:
            if parent != config.LIBRARY_DIR and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass


def delete_file(book_id: int, file_id: int, delete_from_disk: bool = True) -> bool:
    """Remove one format. Deleting the last format deletes the book. Returns True if book remains."""
    f = db.get_file(file_id)
    if not f or f["book_id"] != book_id:
        return db.get_book(book_id) is not None
    if len(db.list_files(book_id)) <= 1:
        delete_book(book_id, delete_file=delete_from_disk)
        return False
    if delete_from_disk:
        _remove_from_disk(config.LIBRARY_DIR / f["file_path"])
    db.delete_file_row(file_id)
    db.sync_primary(book_id)
    return True


# ------------------------------------------------------------------ watchers

INGEST_SKIP = (".part", ".tmp", ".crdownload", ".download", ".partial")
recent_ingest: "collections.deque[dict]" = collections.deque(maxlen=30)
_copied: set[tuple[str, float]] = set()  # files we could only copy (no permission to remove them)
PERM_HINT = ("Imported as a copy: Bookhoard isn't allowed to remove files from this folder, so the original stays "
             "there. Run Shelfmark (or whatever writes here) as PUID=99 / PGID=100, or fix the folder's permissions.")
_ingest_lock = threading.Lock()


def _ingest_candidates():
    failed = config.INGEST_DIR / "_failed"
    for p in sorted(config.INGEST_DIR.rglob("*")):
        if not p.is_file() or p.name.startswith(".") or failed in p.parents:
            continue
        if p.suffix.lower() in INGEST_SKIP or file_format(p) not in config.ALLOWED_FORMATS:
            continue  # covers, .opf sidecars and half-written files from download tools stay put
        yield p


def _prune_empty_dirs() -> None:
    """Download tools such as Shelfmark may write into subfolders; drop them once emptied."""
    dirs = sorted((d for d in config.INGEST_DIR.rglob("*") if d.is_dir() and d.name != "_failed"),
                  key=lambda d: len(d.parts), reverse=True)
    for d in dirs:
        try:
            d.rmdir()  # only succeeds when empty
        except OSError:
            pass


def add_to_download_shelf(book_id: int | None) -> None:
    """DOWNLOAD_SHELF setting: put downloaded books on a shelf (silently skipped if it's gone)."""
    sid = config.DOWNLOAD_SHELF
    if book_id and sid and db.get_shelf(sid):
        db.add_to_shelf(sid, book_id)


def scan_ingest_once() -> int:
    if not _ingest_lock.acquire(blocking=False):
        return 0  # a scan is already running (watcher vs. "scan now")
    try:
        count = 0
        now = time.time()
        for p in _ingest_candidates():
            try:
                if now - p.stat().st_mtime < 5:  # still being written
                    continue
                name = p.name
                can_remove = os.access(p.parent, os.W_OK)
                if not can_remove:
                    key = (str(p), p.stat().st_mtime)
                    if key in _copied:
                        continue
                    _copied.add(key)
                    log.warning("no permission to remove %s – importing a copy", p)
                book_id = import_file(p, move=can_remove)
                if book_id:
                    count += 1
                    add_to_download_shelf(book_id)
                    b = db.get_book(book_id) or {}
                    entry = {"book_id": book_id, "file": name, "title": b.get("title") or name, "at": int(time.time())}
                    if not can_remove:
                        entry["warning"] = PERM_HINT
                    recent_ingest.appendleft(entry)
            except FileNotFoundError:
                continue  # moved away by someone else meanwhile
            except Exception as e:
                log.exception("import failed for %s: %s", p, e)
                failed = config.INGEST_DIR / "_failed"
                failed.mkdir(exist_ok=True)
                try:
                    shutil.move(str(p), str(failed / p.name))
                except OSError:
                    pass
                recent_ingest.appendleft({"book_id": None, "file": p.name, "title": p.name,
                                          "error": str(e)[:200], "at": int(time.time())})
        if count:
            _prune_empty_dirs()
        return count
    finally:
        _ingest_lock.release()


def scan_library_once() -> int:
    """Pick up files dropped straight into the library folder, and forget missing ones."""
    known = {r[0] for r in db.query("SELECT file_path FROM book_files")}
    count = 0
    for p in sorted(config.LIBRARY_DIR.rglob("*")):
        if not p.is_file():
            continue
        fmt = file_format(p)
        if fmt not in config.ALLOWED_FORMATS:
            continue
        rel = str(p.relative_to(config.LIBRARY_DIR))
        if rel in known:
            continue
        digest = md5sum(p)
        if db.has_md5(digest):
            continue
        meta = ebookmeta.read_metadata(p)
        existing = find_book_for(meta.get("title", ""), meta.get("authors", []), fmt, rel)
        if existing:
            db.add_file(existing, rel, fmt, p.stat().st_size, digest)
        else:
            book_id = db.insert_book({**meta, "sort_title": sort_title(meta.get("title", "")),
                                      "file_path": rel, "format": fmt,
                                      "size": p.stat().st_size, "md5": digest})
            cover = ebookmeta.extract_cover(p)
            if cover:
                db.update_book(book_id, set_cover(book_id, cover))
        count += 1
    # forget files that disappeared; books with no files left go too
    for f in db.query("SELECT id, book_id, file_path FROM book_files"):
        if not (config.LIBRARY_DIR / f["file_path"]).exists():
            db.delete_file_row(f["id"])
            if db.list_files(f["book_id"]):
                db.sync_primary(f["book_id"])
            else:
                db.delete_book(f["book_id"])
                cover_file(f["book_id"]).unlink(missing_ok=True)
    return count


def start_watcher() -> None:
    def loop():
        try:
            n = scan_library_once()
            if n:
                log.info("library scan found %s new files", n)
            m = merge_duplicates()
            if m:
                log.info("merged %s duplicate books into multi-format entries", m)
            unify_author_variants()
            backfill_cover_colors()
        except Exception:
            log.exception("library scan failed")
        while True:
            try:
                scan_ingest_once()
            except Exception:
                log.exception("ingest scan failed")
            try:
                from . import kepub, reading
                kepub.convert_pending()           # KEPUB for new EPUBs (setting AUTO_KEPUB)
                reading.backfill_digests()        # KOReader sync: new or rewritten files
            except Exception:
                log.exception("background file tasks failed")
            time.sleep(config.SCAN_INTERVAL)

    threading.Thread(target=loop, name="ingest-watcher", daemon=True).start()
