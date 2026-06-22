#!/usr/bin/env python3
"""Stream a kaikki.org Wiktextract JSONL dump into a per-language SQLite db.

Usage:
    python extract_kaikki.py <input.jsonl> <lang_code> [--output PATH] [--batch-size N]

Idempotent: drops and rebuilds the `entries` table each run.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

BATCH_SIZE_DEFAULT = 10_000


def iter_entries(jsonl_path: Path):
    with jsonl_path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                print(f"skip malformed json at line {lineno}", file=sys.stderr)
                continue

            word = entry.get("word")
            senses = entry.get("senses")
            if not word or not senses:
                continue

            glosses = senses[0].get("glosses")
            if not glosses:
                continue

            yield word, entry.get("pos"), glosses[0]


def build_db(jsonl_path: Path, db_path: Path, batch_size: int) -> int:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA journal_mode = MEMORY")
    cur = conn.cursor()

    cur.execute("DROP TABLE IF EXISTS entries")
    cur.execute(
        """
        CREATE TABLE entries (
            word TEXT NOT NULL,
            pos TEXT,
            gloss TEXT NOT NULL
        )
        """
    )

    total = 0
    batch = []
    for row in iter_entries(jsonl_path):
        batch.append(row)
        if len(batch) >= batch_size:
            cur.executemany("INSERT INTO entries (word, pos, gloss) VALUES (?, ?, ?)", batch)
            total += len(batch)
            batch.clear()
            conn.commit()
            print(f"  ...{total} rows inserted", file=sys.stderr)

    if batch:
        cur.executemany("INSERT INTO entries (word, pos, gloss) VALUES (?, ?, ?)", batch)
        total += len(batch)
        conn.commit()

    cur.execute("CREATE INDEX idx_word ON entries(word)")
    cur.execute("CREATE INDEX idx_word_pos ON entries(word, pos)")
    conn.commit()
    conn.close()
    return total


def main():
    parser = argparse.ArgumentParser(description="Convert a kaikki.org JSONL dump to SQLite.")
    parser.add_argument("input", type=Path, help="path to kaikki.org-dictionary-<Lang>.jsonl")
    parser.add_argument("lang_code", help="language code, e.g. es, ja, en")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="output sqlite path (default: data/kaikki_<lang_code>.sqlite)",
    )
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE_DEFAULT)
    args = parser.parse_args()

    if not args.input.exists():
        sys.exit(f"input file not found: {args.input}")

    db_path = args.output or Path("data") / f"kaikki_{args.lang_code}.sqlite"

    print(f"building {db_path} from {args.input} ...", file=sys.stderr)
    total = build_db(args.input, db_path, args.batch_size)
    print(f"done: {total} rows -> {db_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
