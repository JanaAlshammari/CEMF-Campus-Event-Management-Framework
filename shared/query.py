"""Small SQL query helpers shared by services."""


def escape_like(term: str) -> str:
    """Escape LIKE wildcards so user input is matched literally (use with ``escape="\\\\"``)."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_pattern(term: str) -> str:
    """Return a ``%term%`` pattern with wildcards in `term` escaped."""
    return f"%{escape_like(term.strip())}%"
