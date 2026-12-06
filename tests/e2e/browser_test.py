"""Real-browser test of uploads (Playwright + Chromium).

Run the app with Vercel's body limit simulated and Gemini failing, then this script:
  MCM_LLM_MODE=gemini GEMINI_API_KEY=invalid MCM_SIMULATE_BODY_LIMIT=4500000 MCM_RUNS_DIR=/tmp/e2e-runs \
      uvicorn app.web:app --port 8090
  python tests/e2e/browser_test.py            (needs /tmp/e2e-files, see make_files below)
Set BASE to test another URL.
"""
import os
import glob, sys, time
from playwright.sync_api import sync_playwright

BASE = os.getenv("BASE", "http://localhost:8090")


def make_files():
    os.makedirs("/tmp/e2e-files", exist_ok=True)
    for name, size in [("hdfc_statement_scan.pdf", 12_500_000), ("itr_fy25_scan.pdf", 6_000_000), ("too_big.pdf", 21_500_000)]:
        with open(f"/tmp/e2e-files/{name}", "wb") as fh:
            fh.write(b"%PDF-1.4\n" + os.urandom(size))


make_files()
sample = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", "..", "samples", "case_a_good", "*")))
errors, results = [], []

def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail else ""))

with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1280, "height": 900})
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    failed_requests = []
    pg.on("requestfailed", lambda r: failed_requests.append(r.url))
    statuses = []
    pg.on("response", lambda r: statuses.append((r.request.method, r.url, r.status)))

    # 1. New file: 12 sample docs + 12.5 MB scan, through the real form
    pg.goto(BASE + "/")
    pg.set_input_files("form[data-chunked] input[type=file]", sample + ["/tmp/e2e-files/hdfc_statement_scan.pdf"])
    pg.click("form[data-chunked] button[type=submit]")
    pg.wait_for_url("**/cases/2*", timeout=120000)
    pg.wait_for_load_state("networkidle")
    url1 = pg.url
    html = pg.content()
    check("new file: report opens after chunked upload", "/cases/" in url1, url1)
    check("new file: 12.5 MB scan listed", "hdfc_statement_scan.pdf" in html)
    check("new file: unread-document banner shown", "couldn't be read" in html)
    check("no request got 413", not any(s == 413 for _, _, s in statuses), str([u for m, u, s in statuses if s == 413][:2]))
    big_puts = [u for m, u, s in statuses if m == "PUT"]
    check("big file sent as several chunks", len(big_puts) >= 5, f"{len(big_puts)} PUT requests")
    pg.screenshot(path="/tmp/e2e/1_report.png", full_page=False)

    # 2. Add documents from the report page (6 MB file)
    statuses.clear()
    pg.set_input_files("form[data-parent] input[type=file]", ["/tmp/e2e-files/itr_fy25_scan.pdf"])
    pg.click("form[data-parent] button[type=submit]")
    pg.wait_for_url(lambda u: u != url1 and "/cases/2" in u, timeout=120000)
    pg.wait_for_load_state("networkidle")
    html = pg.content()
    check("add documents: new version opens", "version 2" in html)
    url2 = pg.url

    # 3. Sales page upload
    pg.goto(url2 + "/sales")
    pg.set_input_files("form[data-chunked] input[type=file]", ["/tmp/e2e-files/itr_fy25_scan.pdf"])
    pg.click("form[data-chunked] button[type=submit]")
    pg.wait_for_url(lambda u: "/cases/2" in u and not u.endswith("/sales") and u != url2, timeout=120000)
    check("sales page: upload re-runs into version 3", "version 3" in pg.content())

    # 4. A 21.5 MB file is refused in the browser with a clear message, no navigation
    pg.goto(BASE + "/")
    pg.set_input_files("form[data-chunked] input[type=file]", ["/tmp/e2e-files/too_big.pdf"])
    pg.click("form[data-chunked] button[type=submit]")
    pg.wait_for_selector(".mcm-progress.err", timeout=20000)
    msg = pg.inner_text(".mcm-progress .cds--progress-bar__helper-text")
    check("too-big file: clear error, stays on page", "limit is 20.0 MB" in msg and pg.url.rstrip("/") == BASE, msg)
    pg.screenshot(path="/tmp/e2e/4_too_big.png")

    # 4b. Record a decision on the case (override needs a reason)
    pg.goto(url1)
    pg.select_option("#decision-select", "decline")
    pg.fill("#decision-notes", "Browser test: scan unreadable")
    pg.click("#decision button[type=submit]")
    pg.wait_for_load_state("networkidle")
    check("decision recorded and shown in history", "Browser test: scan unreadable" in pg.content())

    # 4c. Accessibility (axe-core) on the worklist and a case page
    axe = "/tmp/axe.min.js"
    if os.path.exists(axe):
        for name, url in [("worklist", BASE + "/"), ("case page", url1), ("sales page", url2 + "/sales")]:
            pg.goto(url)
            pg.hover("tbody tr") if pg.query_selector("tbody tr") else None   # audit the hovered-row state too
            pg.add_script_tag(path=axe)
            res = pg.evaluate("async () => (await axe.run(document, {resultTypes: ['violations']})).violations.filter(v => ['serious','critical'].includes(v.impact)).map(v => v.id + ' (' + v.nodes.length + ')')")
            check(f"accessibility: no serious/critical axe issues on {name}", not res, "; ".join(res))

    # 5. Mobile layout of the upload progress
    m = b.new_page(viewport={"width": 390, "height": 844})
    m.goto(BASE + "/")
    m.set_input_files("form[data-chunked] input[type=file]", sample[:3])
    m.click("form[data-chunked] button[type=submit]")
    m.wait_for_url("**/cases/2*", timeout=120000)
    check("mobile: upload works", "/cases/" in m.url)
    b.close()

ext = [u for u in failed_requests if not u.startswith("https://1.www.s81c.com/common/carbon/plex/")]
check("only IBM's font CDN failed to load (blocked in this sandbox)", not ext, "; ".join(ext[:3]))
check("no JavaScript errors in the browser", not errors, "; ".join(errors[:3]))
failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
