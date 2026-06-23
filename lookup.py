"""SQLite lookup logic for the meaning extraction API.

Sense-pick rule: if pos given, try (word, pos) match first, else fall back
to word-only match (first row = kaikki's own dump order = usually most
common sense first). No match at all -> caller treats as discarded.
"""
import sqlite3
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).parent / "data"

_connections: dict[str, sqlite3.Connection] = {}


def db_path_for(lang: str) -> Path:
    return DATA_DIR / f"kaikki_{lang}.sqlite"


def has_lang(lang: str) -> bool:
    return db_path_for(lang).exists()


def available_langs() -> list[str]:
    return sorted(p.stem.removeprefix("kaikki_") for p in DATA_DIR.glob("kaikki_*.sqlite"))


def _get_connection(lang: str) -> Optional[sqlite3.Connection]:
    conn = _connections.get(lang)
    if conn is not None:
        return conn
    db_path = db_path_for(lang)
    if not db_path.exists():
        return None
    conn = sqlite3.connect(db_path, check_same_thread=False)
    _connections[lang] = conn
    return conn


def lookup(lang: str, word: str, pos: Optional[str]) -> Optional[tuple[str, str]]:
    """Return (matched_pos, gloss), or None if word has no entry."""
    conn = _get_connection(lang)
    if conn is None:
        return None

    cur = conn.cursor()
    if pos:
        cur.execute(
            "SELECT pos, gloss FROM entries WHERE word = ? AND pos = ? LIMIT 1",
            (word, pos),
        )
        row = cur.fetchone()
        if row is not None:
            return row

    cur.execute("SELECT pos, gloss FROM entries WHERE word = ? LIMIT 1", (word,))
    return cur.fetchone()


def lookup_all(lang: str, word: str, pos: Optional[str]) -> Optional[list[tuple[str, str]]]:
    """Return all (matched_pos, gloss) rows for word, or None if lang missing.

    Same fallback rule as lookup(): pos-filtered rows if any exist, else all
    rows for word regardless of pos.
    """
    conn = _get_connection(lang)
    if conn is None:
        return None

    cur = conn.cursor()
    if pos:
        cur.execute("SELECT pos, gloss FROM entries WHERE word = ? AND pos = ?", (word, pos))
        rows = cur.fetchall()
        if rows:
            return rows

    cur.execute("SELECT pos, gloss FROM entries WHERE word = ?", (word,))
    return cur.fetchall()
