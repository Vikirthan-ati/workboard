"""Team URL slugs shared by team commands and the Team model default."""
import re
import unicodedata


def slugify_team_name(name: str) -> str:
    """Match the client's slugify: lowercase, NFKD, ASCII runs separated by one hyphen."""
    normalized = unicodedata.normalize("NFKD", name.lower())
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", normalized))


RESERVED_TEAM_SLUGS = frozenset({"manageusers", "suggestions"})
