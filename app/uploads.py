"""Chunked uploads, so no single request is bigger than Vercel's 4.5 MB request-body limit.

Browser:  POST /uploads                          -> {"sid": ...}
          PUT  /uploads/{sid}/chunk?name&i&n     (raw bytes, <= CHUNK_MAX each)
          POST /uploads/{sid}/finish             {"files": [{name, size, chunks}], "parent_run_id"?}
Server:   stitches each file back together, checks sizes, runs every hat, deletes the chunks.

Chunks are stored in the same private store as cases (Vercel Blob on Vercel, a folder elsewhere).
"""
from __future__ import annotations

import hashlib
import re
import secrets
from pathlib import Path

from pydantic import BaseModel, Field

CHUNK_MAX = 4_000_000            # server-side cap per chunk (browser sends 3 MB)
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_FILES = 40
MAX_CHUNKS = (MAX_FILE_BYTES // 3_000_000) + 2
SID_RE = re.compile(r"^[a-f0-9]{32}$")


class UploadError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


class FileEntry(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    size: int = Field(ge=0)
    chunks: int = Field(ge=1)


class FinishBody(BaseModel):
    files: list[FileEntry]
    parent_run_id: str | None = None


def new_session() -> str:
    return secrets.token_hex(16)


def clean_name(name: str) -> str:
    n = Path(str(name).replace("\\", "/")).name.strip()[:120]
    if not n or n in (".", ".."):
        raise UploadError(400, "Bad file name")
    return n


def _key(sid: str, name: str, i: int) -> str:
    return f"uploads/{sid}/{hashlib.sha1(name.encode()).hexdigest()[:20]}/{i:03d}"


def check_sid(sid: str) -> None:
    if not SID_RE.match(sid or ""):
        raise UploadError(400, "Bad upload session")


def put_chunk(store, sid: str, name: str, i: int, n: int, data: bytes) -> None:
    check_sid(sid)
    name = clean_name(name)
    if not (1 <= n <= MAX_CHUNKS) or not (0 <= i < n):
        raise UploadError(400, f"Bad chunk index (max {MAX_FILE_BYTES // (1024 * 1024)} MB per file)")
    if len(data) > CHUNK_MAX:
        raise UploadError(413, "Chunk too large")
    store.put(_key(sid, name, i), data)


def assemble(store, sid: str, body: FinishBody) -> list[tuple[str, bytes]]:
    check_sid(sid)
    if not body.files or len(body.files) > MAX_FILES:
        raise UploadError(400, f"Upload between 1 and {MAX_FILES} files.")
    out, used = [], []
    seen: set[str] = set()
    for f in body.files:
        name = clean_name(f.name)
        if f.size > MAX_FILE_BYTES:
            raise UploadError(413, f"{name} is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
        if f.chunks > MAX_CHUNKS:
            raise UploadError(400, f"{name}: too many chunks")
        parts = []
        for i in range(f.chunks):
            k = _key(sid, name, i)
            data = store.get(k)
            if data is None:
                raise UploadError(400, f"{name}: part {i + 1} of {f.chunks} is missing. Please upload again.")
            parts.append(data)
            used.append(k)
        blob = b"".join(parts)
        if len(blob) != f.size:
            raise UploadError(400, f"{name}: received {len(blob)} bytes, expected {f.size}. Please upload again.")
        if name in seen:  # same name twice: keep the last one
            out = [x for x in out if x[0] != name]
        seen.add(name)
        out.append((name, blob))
    try:
        store.delete(used)
    except Exception:
        pass  # leftover chunks are harmless; never fail the case over cleanup
    return out
