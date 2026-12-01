"""Server settings that can be changed from the web UI.

Values come from environment variables (the Unraid template) and can be overridden in the
app; overrides are stored in the `settings` table and applied onto `config` at start and on
save. Secrets, paths and logins are deliberately not editable here.
"""
from __future__ import annotations

import logging
import os

from . import db
from .config import config

log = logging.getLogger("bookhoard.settings")

LANGS = ["", "pl", "en", "de", "fr", "es", "ru", "uk"]
EXTS = ["", "epub", "mobi", "azw3", "fb2", "pdf"]

# key: (type, extra)  – extra = choices for "choice", (min, max) for numbers
SPEC: dict[str, tuple[str, object]] = {
    "DOWNLOADS_ENABLED": ("bool", None),
    "METADATA_SOURCES": ("sources", None),
    "METADATA_FILL_GAPS": ("bool", None),
    "METADATA_LANGUAGE": ("choice", ["pl", "en", "de", "fr", "es", "it", "cs", "uk", "ru", "nl", "pt", "sv"]),
    "GOOGLE_BOOKS_API_KEY": ("secret", 200),
    "HARDCOVER_TOKEN": ("secret", 4000),
    "LC_AUTO_METADATA": ("bool", None),
    "LC_MIN_SCORE": ("float", (0.5, 0.99)),
    "LC_TAG_SOURCE": ("choice", ["categories", "all"]),
    "GENRE_TAGS_ONLY": ("bool", None),
    "EXTRA_GENRES": ("str", 500),
    "BLOCKED_TAGS": ("str", 4000),
    "TAG_CAPITALIZE": ("bool", None),
    "WRITE_EPUB_METADATA": ("bool", None),
    "WRITE_COVER_TO_FILES": ("bool", None),
    "HIRES_COVERS": ("bool", None),
    "AUTO_AUTHOR_PHOTOS": ("bool", None),
    "AUTO_KEPUB": ("bool", None),
    "SHOW_MISSING_VOLUMES": ("bool", None),
    "SHOW_MISSING_AUTHOR_BOOKS": ("bool", None),
    "MISSING_POLISH_ONLY": ("bool", None),
    "AA_DEFAULT_LANG": ("choice", LANGS),
    "AA_DEFAULT_EXT": ("choice", EXTS),
    "SEARCH_SOURCE": ("choice", ["auto", "libgen", "annas"]),
    "SCAN_INTERVAL": ("int", (5, 3600)),
    "DOWNLOAD_SHELF": ("int", (0, 10**9)),
    "OPDS_FORMAT": ("choice", ["both", "kepub", "epub"]),
    "OPDS_PAGE_SIZE": ("int", (10, 200)),
}
# values from the environment, before any override
ENV_DEFAULTS = {k: getattr(config, k) for k in SPEC}


def _parse(key: str, value):
    kind, extra = SPEC[key]
    if kind == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if kind in ("int", "float"):
        try:
            v = int(value) if kind == "int" else float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key}: not a number")
        lo, hi = extra
        if not lo <= v <= hi:
            raise ValueError(f"{key}: must be between {lo} and {hi}")
        return v
    if kind == "secret":
        v = str(value or "").strip()
        if len(v) > extra:
            raise ValueError(f"{key}: too long")
        return v
    if kind == "sources":
        from .providers import parse_list
        items = value if isinstance(value, list) else str(value or "").split(",")
        v = parse_list(",".join(str(x) for x in items))
        if not v:
            raise ValueError(f"{key}: choose at least one metadata source")
        return ",".join(v)
    if kind == "choice":
        v = str(value or "").strip().lower()
        if v not in extra:
            raise ValueError(f"{key}: must be one of {', '.join(x or '(any)' for x in extra)}")
        return v
    v = str(value or "").strip()
    if len(v) > extra:
        raise ValueError(f"{key}: too long")
    return v


def _encode(v) -> str:
    return "true" if v is True else "false" if v is False else str(v)


def load() -> None:
    """Apply stored overrides onto config (called at start)."""
    for row in db.query("SELECT key, value FROM settings"):
        if row["key"] in SPEC:
            try:
                setattr(config, row["key"], _parse(row["key"], row["value"]))
            except ValueError as e:
                log.warning("ignoring stored setting %s", e)


def keep_downloads_for_existing_installs() -> None:
    """Downloads became opt-in. Installs that already used them keep them on (once – after this the
    choice in Settings is respected)."""
    if db.query("SELECT 1 FROM settings WHERE key = '_downloads_migrated'"):
        return
    used = (bool(config.SHELFMARK_URL) or bool(config.AA_API_KEY)
            or bool(db.query("SELECT 1 FROM downloads LIMIT 1")))
    if used and "DOWNLOADS_ENABLED" not in os.environ and \
            not db.query("SELECT 1 FROM settings WHERE key = 'DOWNLOADS_ENABLED'"):
        db.execute("INSERT INTO settings (key, value) VALUES ('DOWNLOADS_ENABLED', 'true')")
        config.DOWNLOADS_ENABLED = True
    db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('_downloads_migrated', '1')")


def current() -> dict:
    stored = {r["key"] for r in db.query("SELECT key FROM settings")}
    out = {}
    for k, (kind, extra) in SPEC.items():
        out[k] = {"value": getattr(config, k), "default": ENV_DEFAULTS[k], "type": kind,
                  "overridden": k in stored}
        if kind == "secret":  # write-only: never sent back to the browser
            out[k] = {"value": "", "default": "", "type": kind, "overridden": k in stored,
                      "set": bool(getattr(config, k)), "from_env": bool(ENV_DEFAULTS[k])}
        if kind == "choice":
            out[k]["choices"] = extra
        elif kind in ("int", "float"):
            out[k]["min"], out[k]["max"] = extra
    out["DOWNLOAD_SHELF"]["shelves"] = [{"id": s["id"], "name": s["name"]} for s in db.list_shelves()]
    return out


def save(values: dict) -> dict:
    """Validate everything first, then store. A value equal to the env default drops the override."""
    parsed = {}
    for k, v in values.items():
        if k not in SPEC:
            raise ValueError(f"unknown setting {k}")
        parsed[k] = _parse(k, v)
    if "hardcover" in (parsed.get("METADATA_SOURCES") or "").split(",") and \
            not parsed.get("HARDCOVER_TOKEN", config.HARDCOVER_TOKEN):
        raise ValueError("METADATA_SOURCES: Hardcover needs an API token (hardcover.app → Settings → API)")
    if parsed.get("DOWNLOAD_SHELF") and not db.get_shelf(parsed["DOWNLOAD_SHELF"]):
        raise ValueError("DOWNLOAD_SHELF: that shelf doesn't exist")
    for k, v in parsed.items():
        if v == ENV_DEFAULTS[k]:
            db.execute("DELETE FROM settings WHERE key = ?", (k,))
        else:
            db.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, _encode(v)))
        setattr(config, k, v)
    return current()


def reset(key: str | None = None) -> dict:
    keys = [key] if key else list(SPEC)
    for k in keys:
        if k in SPEC:
            db.execute("DELETE FROM settings WHERE key = ?", (k,))
            setattr(config, k, ENV_DEFAULTS[k])
    return current()


def reset_runtime() -> None:
    """Put env defaults back on config (before re-loading overrides from a restored database)."""
    for k, v in ENV_DEFAULTS.items():
        setattr(config, k, v)
