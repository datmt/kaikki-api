# Meaning Extraction API — Implementation Plan

## Purpose

Standalone FastAPI service that takes a list of words (optionally with part-of-speech) and a language code, and returns the word's meaning (gloss) sourced from kaikki.org (Wiktextract) data. This service is consumed by flashcard-building pipelines (e.g. this repo's `build_db.py`), but lives in its own project — it has no flashcard-specific logic and should be reusable by any downstream consumer.

## Scope

- In scope: lang-keyed lookup of word → (pos, top gloss), served over HTTP, backed by preprocessed kaikki.org dumps.
- Out of scope: flashcard generation, example sentences, audio/image generation, multi-sense disambiguation beyond "top sense", redistribution of full Wiktextract data.

## Data source

- Raw input: kaikki.org JSONL dumps (Wiktextract), one dump per language (`kaikki.org-dictionary-<Lang>.jsonl` or similar, per kaikki's naming).
- License: Wiktextract data is derived from Wiktionary (CC-BY-SA / GFDL). If meanings from this service end up in a publicly shipped artifact downstream (e.g. `vocab_public.db` on GH Pages), attribution may be required — flag this to whoever owns that pipeline, not this service's problem to solve.

## Preprocessing step (offline, run once per language)

Script: `extract_kaikki.py` (or similar), run manually/on a schedule when kaikki updates a dump.

1. Stream-parse the lang's JSONL dump (don't load whole file into memory — use line-by-line `json.loads`).
2. For each entry, extract: `word`, `pos`, top sense's gloss (first item in `senses[0].glosses`, or first `senses[0].gloss` depending on kaikki's exact schema — verify against a sample).
3. Write to a per-language SQLite db: `kaikki_<langcode>.sqlite`, table:
   ```sql
   CREATE TABLE entries (
     word TEXT NOT NULL,
     pos TEXT,
     gloss TEXT NOT NULL
   );
   CREATE INDEX idx_word ON entries(word);
   CREATE INDEX idx_word_pos ON entries(word, pos);
   ```
4. A word may have multiple rows (one per pos, or even multiple per pos if kaikki lists multiple etymologies) — that's fine, lookup logic below picks one.
5. Re-run this script whenever the source dump is updated; it's idempotent (drop + rebuild table).

## Lookup / sense-pick logic (used by the API at request time)

Given `(word, lang)` and optional `pos`:

1. If `pos` given: query `entries WHERE word = ? AND pos = ?`, take first row. If no match, fall back to step 2.
2. If no `pos` given (or step 1 found nothing): query `entries WHERE word = ?`, take first row (first-inserted = first-in-dump = kaikki's own ordering, which is generally most-common-sense-first for well-curated entries).
3. If still no match: word is **discarded** — not included in output. Log it (word, lang, requested pos if any) at INFO/WARN level server-side.

This keeps the contract simple: **top sense only**, no ranked alternatives returned. Good enough for flashcard use — avoids overwhelming downstream consumers with sense-disambiguation work they don't want.

## Service architecture

- FastAPI app, one process.
- At startup: discover available `kaikki_<langcode>.sqlite` files in a configured data directory. Open one SQLite connection per language lazily (on first request for that lang) and keep it cached — don't reopen per request.
- No in-memory full-dict preload required unless SQLite lookups prove too slow in practice (unlikely — indexed point lookups on SQLite are fast even for millions of rows).

## API contract

### `POST /extract/{lang}`

- **Path param**: `lang` — language code (`ja`, `ko`, `en`, `es`, ...). Must match an available preprocessed SQLite db; otherwise `404` with a clear error body (`{"error": "no data for lang 'xx'"}`).
- **Request body**: multipart file upload, field name `file`. CSV file, UTF-8, one word per line:
  ```csv
  word,pos
  食べる,verb
  猫,noun
  ```
  or, if POS isn't available:
  ```csv
  word
  食べる
  猫
  ```
  - First line is always a header (`word,pos` or `word`). Service detects which by parsing the header row, not by column count guessing.
  - `pos` column, when present, may have empty values for individual rows — treat empty as "no pos given" for that row (falls back to step 2 of lookup logic).

- **Response**: `200 OK`, JSON body:
  ```json
  {
    "lang": "ja",
    "results": [
      {"word": "食べる", "pos": "verb", "meaning": "to eat"},
      {"word": "猫", "pos": "noun", "meaning": "cat"}
    ],
    "discarded": ["xyz123"],
    "counts": {"requested": 3, "returned": 2, "discarded": 1}
  }
  ```
  - `results` omits any word with no match (per discard rule above) — caller gets a shorter list back, not nulls.
  - `discarded` lists the words that had no match, so the caller can decide what to do (skip, re-check spelling, try another source).
  - JSON body is fine at expected scale (up to a few thousand words ≈ low hundreds of KB) — no need for streaming or file-based responses. See "Non-decisions" below.

- **Error responses**:
  - `400` — malformed CSV (no header, wrong header name, empty file).
  - `404` — unknown `lang`.
  - `413` — request body exceeds a configured max (see batch cap below).

### Batch size cap

- Reject (`413`) requests with more than e.g. **10,000** word rows. This is a safety valve, not a real limit — typical use case (a few thousand words from a frequency corpus) is far below it. Make the cap a config value, not hardcoded.

### `GET /langs`

- Returns the list of language codes currently available (i.e. which `kaikki_<langcode>.sqlite` files exist), so callers can validate before submitting a big batch.
  ```json
  {"langs": ["ja", "ko", "en", "es"]}
  ```

### `GET /health`

- Standard liveness check, `200 OK` `{"status": "ok"}`.

## Non-decisions / things explicitly deferred

- No ranked multi-sense output — top sense only, by design, for simplicity.
- No CSV response format — JSON only. Caller converts to CSV themselves if needed; at this batch size, JSON parsing cost is negligible on any client.
- No auth/rate-limiting in v1 — assume trusted internal use. Add if the service ever gets exposed beyond local/internal callers.
- No incremental/streaming upload — whole file read into memory per request, fine at the sizes involved (a CSV of a few thousand short lines).

## Suggested project layout

```
meaning-extraction-api/
  app.py                 # FastAPI app, routes
  lookup.py              # SQLite lookup logic (sense-pick rules above)
  extract_kaikki.py      # offline preprocessing script (jsonl -> sqlite)
  data/
    kaikki_ja.sqlite
    kaikki_es.sqlite
    ...
  requirements.txt       # fastapi, uvicorn, python-multipart
```

## Open questions for implementer

- Exact kaikki JSONL schema varies slightly by dump/version — verify the `senses[].glosses` path against a real sample file before writing `extract_kaikki.py`, rather than assuming the structure above is byte-exact.
- Decide refresh cadence for re-running `extract_kaikki.py` when kaikki publishes new dumps (manual is fine for v1).
