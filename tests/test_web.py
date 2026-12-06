import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MCM_RUNS_DIR", str(tmp_path))
    monkeypatch.setenv("MCM_LLM_MODE", "offline")
    import app.config as config
    importlib.reload(config)
    import app.orchestrator as orch
    importlib.reload(orch)
    import app.web as web
    importlib.reload(web)
    return TestClient(web.app)


def test_sample_flow_and_human_decision(client):
    r = client.post("/cases/sample/case_c_decline", follow_redirects=False)
    assert r.status_code == 303
    url = r.headers["location"]
    page = client.get(url)
    assert page.status_code == 200
    assert "Recommend decline" in page.text and "Margin money came back" in page.text
    run_id = url.rsplit("/", 1)[1]
    r2 = client.post(f"/cases/{run_id}/decision", data={"decision": "decline", "notes": "agree"}, follow_redirects=False)
    assert r2.status_code == 303
    data = client.get(f"/api/cases/{run_id}").json()
    assert data["human"][0]["agrees_with_ai"] is True
    home = client.get("/")
    assert "100%" in home.text
    assert client.get(f"/cases/{run_id}/cam.md").text.startswith("# Credit Appraisal Memo")


def test_upload_api(client):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "samples" / "case_a_good"
    files = [("files", (p.name, p.read_bytes(), "text/plain")) for p in sorted(root.iterdir())]
    r = client.post("/api/cases", files=files)
    assert r.status_code == 200
    assert r.json()["decision"]["recommendation"] == "APPROVE_WITH_CONDITIONS"


def test_bad_inputs(client):
    assert client.post("/cases/sample/../../etc", follow_redirects=False).status_code in (404, 405)
    assert client.get("/cases/does-not-exist").status_code == 404
    assert client.post("/cases/x/decision", data={"decision": "hack"}).status_code == 400
    big = ("files", ("big.pdf", b"0" * (20 * 1024 * 1024 + 1), "application/pdf"))
    assert client.post("/api/cases", files=[big]).status_code == 413


def test_open_by_default_even_with_users_set(client, monkeypatch):
    monkeypatch.setenv("MCM_BASIC_AUTH", "credit1:s3cret")
    assert client.get("/").status_code == 200


def test_basic_auth_when_switched_on(client, monkeypatch):
    monkeypatch.setenv("MCM_REQUIRE_LOGIN", "true")
    monkeypatch.setenv("MCM_BASIC_AUTH", "credit1:s3cret")
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("credit1", "wrong")).status_code == 401
    assert client.get("/", auth=("credit1", "s3cret")).status_code == 200


def test_sales_page_and_reupload(client):
    r = client.post("/cases/sample/case_b_pending", follow_redirects=False)
    run_id = r.headers["location"].rsplit("/", 1)[1]
    page = client.get(f"/cases/{run_id}")
    assert "How the file moved through the hats" in page.text and "Investigator" in page.text
    assert "https://wa.me/?text=" in page.text
    sales = client.get(f"/cases/{run_id}/sales")
    assert sales.status_code == 200 and "document(s) needed now" in sales.text
    files = [("files", ("aadhaar.txt", b"DOC_TYPE: aadhaar\nname: Sanjay Ramesh Patil\naadhaar_last4: '7712'\n", "text/plain"))]
    r2 = client.post(f"/cases/{run_id}/documents", files=files, follow_redirects=False)
    assert r2.status_code == 303
    v2 = r2.headers["location"].rsplit("/", 1)[1]
    data = client.get(f"/api/cases/{v2}").json()
    assert data["version"] == 2 and any(x["status"] == "received" and "Aadhaar" in x["item"] for x in data["requests"])
    assert "newer version" in client.get(f"/cases/{run_id}").text
    assert client.post("/cases/nope/documents", files=files).status_code == 404


def test_only_real_samples_listed(client):
    from pathlib import Path
    junk = Path(__file__).resolve().parent.parent / "samples" / "__pycache__"
    junk.mkdir(exist_ok=True)
    page = client.get("/").text
    assert "/cases/sample/__pycache__" not in page and "/cases/sample/case_a_good" in page
    assert client.post("/cases/sample/__pycache__").status_code == 404


def test_gemini_health_when_off(client):
    r = client.get("/health/gemini").json()
    assert r["ok"] is False and "off" in r["reason"]


def test_override_needs_a_reason(client):
    r = client.post("/cases/sample/case_c_decline", follow_redirects=False)
    run_id = r.headers["location"].rsplit("/", 1)[1]
    assert client.post(f"/cases/{run_id}/decision", data={"decision": "approve", "notes": ""}).status_code == 400
    ok = client.post(f"/cases/{run_id}/decision", data={"decision": "approve", "notes": "Collateral covers it"}, follow_redirects=False)
    assert ok.status_code == 303
    data = client.get(f"/api/cases/{run_id}").json()
    assert data["human"][0]["agrees_with_ai"] is False and data["human"][0]["notes"] == "Collateral covers it"
