"""Where cases and their uploaded files are kept.

LocalStore  - a folder on disk (default; laptops, EFL servers, tests).
BlobStore   - a PRIVATE Vercel Blob store (used on Vercel, whose disk is temporary).
              Needs BLOB_READ_WRITE_TOKEN, which Vercel sets when a Blob store is
              connected to the project. Files are never public.

Choose with MCM_STORAGE=local|blob. Default: blob when BLOB_READ_WRITE_TOKEN is set, else local.
"""
from __future__ import annotations

import os
from pathlib import Path


class LocalStore:
    kind = "local"

    def __init__(self, root: Path):
        self.root = Path(root)

    def _p(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ValueError("bad key")
        return p

    def put(self, key: str, data: bytes) -> None:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes | None:
        p = self._p(key)
        return p.read_bytes() if p.is_file() else None

    def delete(self, keys: list[str]) -> None:
        for k in keys:
            p = self._p(k)
            if p.is_file():
                p.unlink()

    def list(self, prefix: str) -> list[str]:
        base = self._p(prefix) if prefix else self.root
        d = base if base.is_dir() else base.parent
        if not d.exists():
            return []
        out = []
        for p in d.rglob("*"):
            if p.is_file():
                k = p.relative_to(self.root).as_posix()
                if k.startswith(prefix):
                    out.append(k)
        return sorted(out)


class BlobStore:
    kind = "vercel-blob (private)"

    def __init__(self, prefix: str = "mcm/"):
        from vercel.blob import sync as blob  # imported only when used
        self._b = blob
        self.prefix = prefix

    def put(self, key: str, data: bytes) -> None:
        self._b.put_blob(self.prefix + key, data, access="private", allow_overwrite=True)

    def get(self, key: str) -> bytes | None:
        try:
            return self._b.get_blob(self.prefix + key, access="private").body
        except self._b.BlobNotFoundError:
            return None

    def delete(self, keys: list[str]) -> None:
        if keys:
            self._b.delete_blob([self.prefix + k for k in keys])

    def list(self, prefix: str) -> list[str]:
        n = len(self.prefix)
        return sorted(b.pathname[n:] for b in self._b.query_blobs(prefix=self.prefix + prefix))


def make_store(runs_dir: Path):
    kind = os.getenv("MCM_STORAGE", "").lower() or ("blob" if os.getenv("BLOB_READ_WRITE_TOKEN") else "local")
    return BlobStore() if kind == "blob" else LocalStore(runs_dir)
