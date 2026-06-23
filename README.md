# kaikki-api

Small FastAPI service that looks up word meanings from [kaikki.org](https://kaikki.org) (Wiktextract) dictionary dumps. Give it a word (and optionally a part of speech), get back the top gloss. Supports single lookups and batch CSV uploads.

Built for flashcard/vocab pipelines, but has no flashcard-specific logic — usable by anything that needs word → meaning lookups.

## How it works

1. **Offline preprocessing** (`extract_kaikki.py`): streams a kaikki.org JSONL dump and writes a per-language SQLite db (`data/kaikki_<lang>.sqlite`) with `(word, pos, gloss)` rows, indexed on `word` and `(word, pos)`.
2. **API** (`app.py` / `lookup.py`): on request, looks up the word in the matching lang's SQLite db. SQLite connections are opened lazily per language and cached for the process lifetime.

**Sense-pick rule**: top sense only.
- If `pos` given: try `(word, pos)` match first.
- Else (or no match): fall back to word-only match, taking the first row (kaikki's own dump order, usually most-common-sense-first).
- No match at all → word is discarded, not returned with a null.

No ranked multi-sense output, no auth/rate-limiting — see `MEANING_EXTRACTION_API_PLAN.md` for full design rationale and non-decisions.

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

### Build a language db

Download a dump from kaikki.org (e.g. `kaikki.org-dictionary-Spanish.jsonl`), then:

```bash
uv run python extract_kaikki.py kaikki.org-dictionary-Spanish.jsonl es
```

This writes `data/kaikki_es.sqlite`. Re-run anytime the source dump updates — idempotent (drops and rebuilds the table).

```
usage: extract_kaikki.py <input.jsonl> <lang_code> [--output PATH] [--batch-size N]
```

### Run the API

```bash
./run-local.sh
```

Or directly:

```bash
uv run uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```

`PORT` env var overrides the port (default `8000`).

### Docker

```bash
docker compose up --build
```

Mounts `./data` into the container so prebuilt `.sqlite` files are picked up without rebuilding the image.

## API

### `GET /health`

Liveness check.

```json
{"status": "ok"}
```

### `GET /langs`

List language codes with an available db.

```json
{"langs": ["es"]}
```

### `GET /word/{lang}/{word}`

Look up a single word. Optional `?pos=` query param.

```bash
curl "http://localhost:8000/word/es/gato?pos=noun"
```

```json
{
  "lang": "es",
  "word": "gato",
  "glosses": [{"pos": "noun", "gloss": "cat"}]
}
```

`404` if `lang` has no data.

### `POST /extract/{lang}`

Batch lookup. Multipart upload, field name `file`, CSV with header `word` or `word,pos`:

```csv
word,pos
gato,noun
correr,verb
```

```bash
curl -X POST "http://localhost:8000/extract/es" -F "file=@words.csv"
```

```json
{
  "lang": "es",
  "results": [
    {"word": "gato", "pos": "noun", "meaning": "cat"},
    {"word": "correr", "pos": "verb", "meaning": "to run"}
  ],
  "discarded": ["xyz123"],
  "counts": {"requested": 3, "returned": 2, "discarded": 1}
}
```

- `results` omits unmatched words; `discarded` lists them by name.
- Errors: `400` malformed CSV/header/encoding, `404` unknown `lang`, `413` batch exceeds `MAX_BATCH_SIZE` (default `10000`, configurable via env var).

## Project layout

```
app.py              FastAPI routes
lookup.py            SQLite lookup + sense-pick logic
extract_kaikki.py    offline JSONL -> SQLite preprocessing
data/                per-language kaikki_<lang>.sqlite dbs (gitignored)
```

## License note

Wiktextract data derives from Wiktionary (CC-BY-SA / GFDL). If meanings from this service end up in a publicly shipped artifact, attribution may be required downstream.
