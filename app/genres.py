"""Genres (lubimyczytac.pl categories, split into single genres).

Only these are kept as tags when tags come from lubimyczytac or from a file's own
metadata (Calibre's LubimyCzytac plugin writes every reader tag into the EPUB).
Extra genres can be added with the EXTRA_GENRES setting (comma-separated).
"""
from .config import config

GENRES = {
    # lubimyczytac categories ("fantasy, science fiction" → two genres)
    "biografia", "autobiografia", "pamiętnik", "biznes", "finanse", "dramat", "erotyka",
    "ezoteryka", "senniki", "horoskopy", "fantasy", "science fiction", "historia", "hobby", "horror",
    "komiksy", "kryminał", "sensacja", "thriller", "kuchnia", "przepisy kulinarne",
    "literatura dziecięca", "literatura młodzieżowa", "literatura obyczajowa", "romans",
    "literatura piękna", "literatura podróżnicza", "literatura faktu", "militaria", "wojskowość",
    "nauki humanistyczne", "nauki przyrodnicze", "nauki społeczne", "nauki ścisłe", "informatyka",
    "matematyka", "poezja", "poradniki", "popularnonaukowa", "powieść historyczna",
    "publicystyka literacka i eseje", "publicystyka", "eseje", "religia", "reportaż",
    "rozwój osobisty", "satyra", "sport", "sztuka", "technika", "turystyka", "mapy", "atlasy",
    "zdrowie", "medycyna", "psychologia", "filozofia", "etyka", "językoznawstwo", "nauka języków",
    "baśnie", "legendy", "podania", "książki obrazkowe", "opowiadania", "nowela", "audiobooki",
    # common names for the same genres (Calibre plugins, other sources)
    "fantastyka", "fantastyka naukowa", "sci-fi", "kryminał i sensacja", "literatura współczesna",
    "literatura obyczajowa i romans", "obyczajowa", "przygodowa", "literatura przygodowa",
    "literatura kobieca",
    "historyczna", "dla dzieci", "dla młodzieży", "young adult", "romance", "mystery", "crime",
    "biography", "history", "poetry", "nonfiction", "non-fiction",
}


def allowed() -> set[str]:
    extra = {g.strip().lower() for g in config.EXTRA_GENRES.split(",") if g.strip()}
    return GENRES | extra


def is_genre(tag: str) -> bool:
    return (tag or "").strip().lower() in allowed()


def blocked() -> set[str]:
    return {g.strip().lower() for g in config.BLOCKED_TAGS.split(",") if g.strip()}


def only_genres(tags: list[str] | None) -> list[str]:
    """Filter tags coming from lubimyczytac / files: never blocked ones, and only genres if so configured."""
    bl = blocked()
    tags = [t for t in (tags or []) if (t or "").strip().lower() not in bl]
    if not config.GENRE_TAGS_ONLY:
        return tags
    return [t for t in tags if is_genre(t)]


def block(tags: list[str]) -> str:
    """Add tags to BLOCKED_TAGS (stored as a setting). Returns the new value."""
    from . import settings
    have = [g.strip() for g in config.BLOCKED_TAGS.split(",") if g.strip()]
    low = {g.lower() for g in have}
    for t in tags:
        t = (t or "").strip()
        if t and t.lower() not in low:
            have.append(t)
            low.add(t.lower())
    settings.save({"BLOCKED_TAGS": ", ".join(have)})
    return config.BLOCKED_TAGS
