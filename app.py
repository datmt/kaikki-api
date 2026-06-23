"""FastAPI app: meaning extraction over kaikki.org-derived SQLite dbs."""
import csv
import io
import os
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

import lookup

MAX_BATCH_SIZE = int(os.environ.get("MAX_BATCH_SIZE", "10000"))

app = FastAPI(title="Meaning Extraction API")


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def _parse_csv(raw: bytes) -> list[tuple[str, Optional[str]]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="file is not valid UTF-8")

    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise HTTPException(status_code=400, detail="empty file")

    header = [h.strip().lower() for h in header]
    if header == ["word", "pos"]:
        has_pos = True
    elif header == ["word"]:
        has_pos = False
    else:
        raise HTTPException(status_code=400, detail="header must be 'word' or 'word,pos'")

    rows: list[tuple[str, Optional[str]]] = []
    for r in reader:
        if not r or not r[0].strip():
            continue
        word = r[0].strip()
        pos = None
        if has_pos and len(r) > 1:
            pos = r[1].strip() or None
        rows.append((word, pos))
    return rows


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/langs")
def langs():
    return {"langs": lookup.available_langs()}


@app.get("/word/{lang}/{word}")
def word(lang: str, word: str, pos: Optional[str] = None):
    if not lookup.has_lang(lang):
        raise HTTPException(status_code=404, detail=f"no data for lang '{lang}'")

    rows = lookup.lookup_all(lang, word, pos)
    return {
        "lang": lang,
        "word": word,
        "glosses": [{"pos": row_pos, "gloss": gloss} for row_pos, gloss in rows],
    }


@app.post("/extract/{lang}")
async def extract(lang: str, file: UploadFile = File(...)):
    if not lookup.has_lang(lang):
        raise HTTPException(status_code=404, detail=f"no data for lang '{lang}'")

    raw = await file.read()
    rows = _parse_csv(raw)

    if len(rows) > MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=413,
            detail=f"batch size {len(rows)} exceeds max {MAX_BATCH_SIZE}",
        )

    results = []
    discarded = []
    for word, pos in rows:
        match = lookup.lookup(lang, word, pos)
        if match is None:
            discarded.append(word)
            continue
        matched_pos, gloss = match
        results.append({"word": word, "pos": matched_pos, "meaning": gloss})

    return {
        "lang": lang,
        "results": results,
        "discarded": discarded,
        "counts": {
            "requested": len(rows),
            "returned": len(results),
            "discarded": len(discarded),
        },
    }
