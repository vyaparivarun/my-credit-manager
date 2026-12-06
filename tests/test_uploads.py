"""Chunked uploads under a simulated Vercel 4.5 MB request limit (the 413 bug of 6 Dec)."""
import hashlib
import importlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
LIMIT = 4_500_000
CHUNK = 3_000_000


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MCM_RUNS_DIR", str(tmp_path))
    monkeypatch.setenv("MCM_LLM_MODE", "offline")
    monkeypatch.setenv("MCM_SIMULATE_BODY_LIMIT", str(LIMIT))
    import app.config as config
    importlib.reload(config)
    import app.orchestrator as orch
    importlib.reload(orch)
    import app.web as web
    importlib.reload(web)
    c = TestClient(web.app)
    c.store_root = tmp_path
    yield c
    monkeypatch.delenv("MCM_SIMULATE_BODY_LIMIT")
    importlib.reload(web)


def chunked_upload(c, files, parent=None):
    sid = c.post("/uploads").json()["sid"]
    entries = []
    for name, data in files:
        n = max(1, -(-len(data) // CHUNK))
        for i in range(n):
            part = data[i * CHUNK:(i + 1) * CHUNK]
            r = c.put(f"/uploads/{sid}/chunk", params={"name": name, "i": i, "n": n}, content=part,
                      headers={"Content-Type": "application/octet-stream"})
            assert r.status_code == 200, r.text
        entries.append({"name": name, "size": len(data), "chunks": n})
    body = {"files": entries}
    if parent:
        body["parent_run_id"] = parent
    return sid, c.post(f"/uploads/{sid}/finish", json=body)


def sample_files(case="case_a_good"):
    return [(p.name, p.read_bytes()) for p in sorted((SAMPLES / case).iterdir()) if p.is_file()]


def test_old_single_request_upload_hits_the_limit(client):
    big = ("statement_scan.pdf", os.urandom(6_000_000))
    r = client.post("/cases", files=[("files", (big[0], big[1], "application/pdf"))])
    assert r.status_code == 413      # this is exactly what users saw on Vercel


def test_large_pack_goes_through_in_chunks(client):
    big = os.urandom(12_500_000)    # 12.5 MB scanned statement
    files = sample_files() + [("hdfc_statement_scan.pdf", big)]
    sid, r = chunked_upload(client, files)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    import app.orchestrator as orch
    stored = dict(orch.load_files(run_id))
    assert hashlib.sha256(stored["hdfc_statement_scan.pdf"]).hexdigest() == hashlib.sha256(big).hexdigest()
    assert len(stored) == len(files)
    page = client.get(r.json()["url"])
    assert page.status_code == 200 and "hdfc_statement_scan.pdf" in page.text
    # chunks cleaned up
    leftovers = [f for f in (client.store_root / "uploads" / sid).rglob("*") if f.is_file()]
    assert leftovers == []


def test_add_documents_in_chunks(client):
    _, r = chunked_upload(client, sample_files("case_b_pending"))
    v1 = r.json()["run_id"]
    extra = [("aadhaar.txt", b"DOC_TYPE: aadhaar\nname: Sanjay Ramesh Patil\naadhaar_last4: '7712'\n"),
             ("itr_fy25_scan.pdf", os.urandom(5_200_000))]
    _, r2 = chunked_upload(client, extra, parent=v1)
    assert r2.status_code == 200, r2.text
    data = client.get(f"/api/cases/{r2.json()['run_id']}").json()
    assert data["version"] == 2 and data["parent_run_id"] == v1
    assert any(x["status"] == "received" and "Aadhaar" in x["item"] for x in data["requests"])


@pytest.mark.parametrize("sid,params,body,status", [
    ("not-a-session", {"name": "a.pdf", "i": 0, "n": 1}, b"x", 400),
    ("0" * 32, {"name": "a.pdf", "i": 3, "n": 2}, b"x", 400),
    ("0" * 32, {"name": "a.pdf", "i": 0, "n": 99}, b"x", 400),
    ("0" * 32, {"name": "..", "i": 0, "n": 1}, b"x", 400),
    ("0" * 32, {"name": "a.pdf", "i": 0, "n": 1}, b"x" * 4_000_001, 413),
])
def test_chunk_validation(client, sid, params, body, status):
    r = client.put(f"/uploads/{sid}/chunk", params=params, content=body)
    assert r.status_code == status


def test_path_traversal_name_is_flattened(client):
    _, r = chunked_upload(client, [("../../etc/passwd", b"hello")])
    assert r.status_code == 200
    import app.orchestrator as orch
    assert [n for n, _ in orch.load_files(r.json()["run_id"])] == ["passwd"]
    assert not (client.store_root.parent / "etc").exists()


def test_finish_rejects_bad_manifests(client):
    sid = client.post("/uploads").json()["sid"]
    client.put(f"/uploads/{sid}/chunk", params={"name": "a.pdf", "i": 0, "n": 2}, content=b"abc")
    r = client.post(f"/uploads/{sid}/finish", json={"files": [{"name": "a.pdf", "size": 3, "chunks": 2}]})
    assert r.status_code == 400 and "missing" in r.json()["detail"]
    r = client.post(f"/uploads/{sid}/finish", json={"files": [{"name": "a.pdf", "size": 999, "chunks": 1}]})
    assert r.status_code == 400 and "expected" in r.json()["detail"]
    r = client.post(f"/uploads/{sid}/finish", json={"files": [{"name": f"f{i}", "size": 1, "chunks": 1} for i in range(41)]})
    assert r.status_code == 400
    r = client.post(f"/uploads/{sid}/finish", json={"files": [{"name": "a", "size": 25 * 1024 * 1024, "chunks": 9}]})
    assert r.status_code == 413
    r = client.post(f"/uploads/{sid}/finish", json={"files": [{"name": "a.pdf", "size": 3, "chunks": 1}], "parent_run_id": "nope"})
    assert r.status_code == 404


def test_every_request_stays_under_the_limit(client):
    sizes = []
    orig = client.request

    def spy(method, url, **kw):
        body = kw.get("content") or b""
        sizes.append(len(body) if isinstance(body, (bytes, bytearray)) else 0)
        return orig(method, url, **kw)
    client.request = spy
    chunked_upload(client, [("big.pdf", os.urandom(19_000_000))])
    assert max(sizes) <= CHUNK < LIMIT
