"""Storage: local folder safety, and the full case flow on (a stand-in for) private Vercel Blob."""
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.orchestrator as orch
from app.integrations.mock import MockSources
from app.storage import BlobStore, LocalStore

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def test_local_store_blocks_path_escape(tmp_path):
    st = LocalStore(tmp_path)
    st.put("runs/a.json", b"{}")
    assert st.get("runs/a.json") == b"{}" and st.list("runs/") == ["runs/a.json"]
    with pytest.raises(ValueError):
        st.put("../evil.txt", b"x")


class FakeBlob:
    """Stand-in for vercel.blob.sync with the same calls and private-only access."""
    class BlobNotFoundError(Exception):
        pass

    def __init__(self):
        self.data = {}

    def put_blob(self, pathname, body, *, access, allow_overwrite=False, **_):
        assert access == "private"
        if pathname in self.data and not allow_overwrite:
            raise RuntimeError("exists")
        self.data[pathname] = bytes(body)

    def get_blob(self, pathname, *, access):
        assert access == "private"
        if pathname not in self.data:
            raise self.BlobNotFoundError()
        return SimpleNamespace(body=self.data[pathname])

    def query_blobs(self, *, prefix=None, **_):
        return [SimpleNamespace(pathname=k) for k in self.data if k.startswith(prefix or "")]


def test_full_flow_on_blob(monkeypatch):
    fake = FakeBlob()
    store = BlobStore.__new__(BlobStore)
    store._b, store.prefix = fake, "mcm/"
    monkeypatch.setattr(orch, "make_store", lambda _root: store)
    files = [(p.name, p.read_bytes()) for p in sorted((SAMPLES / "case_b_pending").iterdir())]
    v1, _ = orch.run_case(files, mode="offline", today=date(2026, 12, 5), sources=MockSources())
    assert all(k.startswith("mcm/") for k in fake.data)
    assert orch.load_run(v1.run_id)[0].run_id == v1.run_id
    v2 = orch.add_documents(v1.run_id, [("aadhaar.txt", b"DOC_TYPE: aadhaar\nname: Sanjay Ramesh Patil\naadhaar_last4: '7712'\n")],
                            mode="offline", today=date(2026, 12, 5), sources=MockSources())
    assert v2.version == 2 and orch.children(v1.run_id) == v2.run_id
    assert [r["run_id"] for r in orch.list_runs()] == [v2.run_id]
