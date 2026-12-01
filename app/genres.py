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
    # English genre tags (from Open Library / Google Books / Hardcover) when metadata isn't Polish
    english = EN_GENRE_NAMES if (config.METADATA_LANGUAGE or "pl").lower() != "pl" else set()
    return GENRES | extra | english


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


# ------------------------------------------------------------------ other metadata sources (English subjects)

# English genre/subject → (English genre, lubimyczytac genre). Open Library, Google Books and Hardcover give
# English subjects; they become Polish lubimyczytac genres when METADATA_LANGUAGE is "pl", English ones otherwise,
# so the library keeps one set of tags.
EN_GENRES: dict[str, tuple[str, str]] = {}
for _pl, _names in {
    "fantasy": ["fantasy", "fantasy fiction", "epic fantasy", "high fantasy", "urban fantasy", "dark fantasy"],
    "science fiction": ["science fiction", "sci-fi", "scifi", "science-fiction", "space opera", "dystopia",
                        "dystopian", "cyberpunk", "dystopias"],
    "horror": ["horror", "horror fiction", "horror tales", "ghost stories", "paranormal"],
    "thriller": ["thriller", "thrillers", "psychological thriller", "suspense fiction"],
    "kryminał": ["mystery", "mystery fiction", "crime", "crime fiction", "detective", "detective fiction",
                 "detective and mystery stories", "mystery and detective stories", "police procedural", "noir"],
    "sensacja": ["suspense", "action", "action & adventure", "espionage", "spy stories"],
    "romans": ["romance", "love stories", "romance fiction", "romantic suspense", "contemporary romance"],
    "erotyka": ["erotica", "erotic fiction"],
    "powieść historyczna": ["historical fiction", "historical", "historical novel", "historical novels"],
    "literatura młodzieżowa": ["young adult", "young adult fiction", "ya", "juvenile fiction", "teen"],
    "literatura dziecięca": ["children's", "childrens", "children's fiction", "children's literature",
                             "juvenile literature", "middle grade"],
    "książki obrazkowe": ["picture books"],
    "biografia": ["biography", "biographies", "biography & autobiography"],
    "autobiografia": ["autobiography"],
    "pamiętnik": ["memoir", "memoirs"],
    "historia": ["history", "world history", "military history"],
    "literatura faktu": ["nonfiction", "non-fiction", "true crime", "true story"],
    "poezja": ["poetry", "poems"],
    "dramat": ["drama", "plays", "theater"],
    "literatura piękna": ["literary fiction", "fiction", "classics", "classic literature", "literature",
                          "novel", "novels", "general fiction"],
    "literatura obyczajowa": ["contemporary", "contemporary fiction", "women's fiction", "family saga",
                              "domestic fiction", "chick lit"],
    "filozofia": ["philosophy"], "psychologia": ["psychology"],
    "poradniki": ["self-help", "self help", "how-to"], "rozwój osobisty": ["personal development", "personal growth"],
    "popularnonaukowa": ["science", "popular science", "nature"], "komiksy": ["comics", "graphic novels", "manga",
                                                                              "comics & graphic novels"],
    "opowiadania": ["short stories", "short story", "anthologies"], "satyra": ["humor", "humour", "satire", "comedy"],
    "literatura podróżnicza": ["travel", "travel writing"], "religia": ["religion", "christianity", "spirituality"],
    "biznes": ["business", "business & economics", "management"], "finanse": ["economics", "finance", "money"],
    "przygodowa": ["adventure", "adventure stories", "adventure fiction"], "eseje": ["essays"],
    "kuchnia": ["cooking", "cookbooks", "food"], "sztuka": ["art", "music", "photography"],
    "sport": ["sports", "sport"], "zdrowie": ["health", "fitness", "health & fitness"], "medycyna": ["medicine", "medical"],
    "militaria": ["war", "military", "war stories", "military fiction"], "baśnie": ["fairy tales", "fairy tale"],
    "legendy": ["mythology", "legends", "folklore"], "reportaż": ["journalism", "reportage"],
    "technika": ["technology", "engineering"], "informatyka": ["computer science", "computers", "programming"],
    "matematyka": ["mathematics", "math"], "nauki społeczne": ["sociology", "social science", "anthropology"],
    "publicystyka": ["politics", "political science", "current affairs"], "nauka języków": ["language learning",
                                                                                            "foreign language study"],
}.items():
    for _i, _n in enumerate(_names):
        EN_GENRES[_n] = (_names[0], _pl)
EN_GENRE_NAMES = {v[0] for v in EN_GENRES.values()}


def foreign(subjects, language: str | None = None, limit: int = 8) -> list[str]:
    """Genre tags from English subjects ("Fiction, horror", "Detective and mystery stories", "nyt:…" …)."""
    lang = (language or config.METADATA_LANGUAGE or "pl").lower()
    out: list[str] = []
    for s in subjects or []:
        s = str(s or "").strip().lower()
        if not s or ":" in s and not s.startswith(("fiction", "juvenile")):
            continue  # "nyt:hardcover-fiction=…", "series:…" and other machine labels
        pieces = [s] + [p.strip() for p in s.replace(" -- ", ",").replace(" & ", ",").replace("/", ",")
                        .replace(";", ",").split(",")]
        hit = None
        for p in pieces:
            p = p.strip(" .")
            if p in EN_GENRES:
                hit = EN_GENRES[p]
                if p not in ("fiction", "literature", "novel", "novels"):
                    break  # prefer a real genre over plain "fiction"
        if not hit:
            continue
        tag = hit[1] if lang == "pl" else hit[0]
        if tag.lower() not in {x.lower() for x in out}:
            out.append(tag)
    # "fiction" alone says little: drop "literatura piękna" when there is a real genre
    plain = {"literatura piękna", "literary fiction"}
    if len(out) > 1:
        out = [t for t in out if t not in plain] or out
    return only_genres(out)[:limit]
