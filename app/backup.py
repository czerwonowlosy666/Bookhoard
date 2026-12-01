"""Backup and restore of Bookhoard's own data: the database (books, metadata, shelves, tags,
authors, settings) plus covers and author photos. The e-book files themselves are not included –
they live in the library folder and are backed up with the rest of your shares."""
from __future__ import annotations

import io
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from . import db
from .config import config

MEDIA_DIRS = ("covers", "authors")
DB_NAME = "bookhoard.db"
MAX_RESTORE = 2 * 1024 ** 3


def export_zip(dest) -> None:
    """Write a backup zip into the file-like `dest`."""
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / DB_NAME
        with db._lock:  # consistent snapshot while nothing else writes
            out = sqlite3.connect(snap)
            db.conn().backup(out)
            out.close()
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("BOOKHOARD-BACKUP.txt",
                       f"Bookhoard backup\ncreated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                       "Contains the database, covers and author photos (no e-book files).\n")
            z.write(snap, DB_NAME)
            for d in MEDIA_DIRS:
                base = config.DATA_DIR / d
                if base.is_dir():
                    for p in sorted(base.rglob("*")):
                        if p.is_file():
                            z.write(p, f"{d}/{p.relative_to(base).as_posix()}", compress_type=zipfile.ZIP_STORED)


def export_bytes() -> bytes:
    buf = io.BytesIO()
    export_zip(buf)
    return buf.getvalue()


def restore(fileobj) -> dict:
    """Replace the current data with a backup. The current state is saved first as an automatic backup."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        try:
            z = zipfile.ZipFile(fileobj)
        except zipfile.BadZipFile:
            raise ValueError("That isn't a zip file.")
        names = z.namelist()
        if DB_NAME not in names:
            raise ValueError("That zip isn't a Bookhoard backup (no bookhoard.db inside).")
        if sum(i.file_size for i in z.infolist()) > MAX_RESTORE:
            raise ValueError("Backup is too large.")
        z.extract(DB_NAME, tmp)
        candidate = tmp / DB_NAME
        try:
            src = sqlite3.connect(candidate)
            ok = src.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        except sqlite3.DatabaseError:
            raise ValueError("The database in the backup is damaged.")
        if ok != "ok" or "books" not in tables:
            src.close()
            raise ValueError("The database in the backup is damaged or not from Bookhoard.")

        # safety net: keep what we have now
        safety = config.DATA_DIR / "backups"
        safety.mkdir(exist_ok=True)
        before = safety / f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        with open(before, "wb") as f:
            export_zip(f)

        with db._lock:
            src.backup(db.conn())  # online copy into the live database
            src.close()
            db._migrate(db.conn())  # an older backup gets the newer columns
            db.conn().commit()
        from . import duplicates, kepub, reading, users
        for mod in (reading, kepub, duplicates, users):  # newer tables, and the first admin
            mod.init()

        restored = 0
        for d in MEDIA_DIRS:
            base = (config.DATA_DIR / d).resolve()
            members = [n for n in names if n.startswith(d + "/") and not n.endswith("/")]
            if not members:
                continue
            base.mkdir(exist_ok=True)
            for old in base.iterdir():
                if old.is_file():
                    old.unlink()
            for n in members:
                target = (base / n[len(d) + 1:]).resolve()
                if base not in target.parents:  # zip-slip guard
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as srcf, open(target, "wb") as out:
                    out.write(srcf.read())
                restored += 1
    from . import settings
    settings.reset_runtime()
    settings.load()
    return {"books": db.stats()["books"], "media": restored, "safety_backup": before.name}
