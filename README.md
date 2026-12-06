# My Credit Manager

An AI first-pass credit review for EFL's credit team, built for **rooftop solar loans (C&I / MSME)**.
Sales uploads the file. Six specialist agents check it, fixed policy rules turn their findings into a
recommendation, and a supervisor agent drafts the credit appraisal memo (CAM). A credit manager makes
the final call, and every override is logged.

> **Status: v0.6 demo.** All eight source checks are built and tested against a TEST server with
> fictional data. None is connected to a real government, bank or bureau source until EFL plugs in its vendor keys.
> The credit policy in `policy/solar_rooftop_v0.yaml` is a placeholder,
> not EFL's. Use dummy data only until EFL credit, IT/infosec and compliance approve.

## Design system

IBM Carbon (official `@carbon/styles` v1.121, self-hosted in `app/static/carbon/`, Apache-2.0) with the g10
theme and IBM Plex. Layout follows SAP Fiori patterns for approval work: a **worklist** (case queue with
filters), an **object page** per case (header with key figures, anchor bar, one section per hat), and an
**approval section** showing the approving authority. Overrides of the AI need a written reason.
Accessibility is checked with axe-core in `tests/e2e/browser_test.py` (no serious or critical issues).

## Hosted demo

- **URL:** https://my-credit-manager.vercel.app (open, no login: test data only). To require a login again,
  set `MCM_REQUIRE_LOGIN=true` in the Vercel project (users are in `MCM_BASIC_AUTH`) and redeploy.
- **Deploys:** every push to `main` on this repo deploys to production on Vercel (region `bom1`, Mumbai).
- **Storage:** cases and uploaded files go to a **private** Vercel Blob store (`my-credit-manager-cases`).
- **Data:** fictional test data only (`MCM_SOURCES=mock`). Gemini reads uploaded documents (`MCM_LLM_MODE=gemini`,
  `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.6-flash`): upload dummy documents only. Real customer data
  belongs on EFL's own infrastructure after IT and compliance approval. Vercel's Hobby plan is for
  non-commercial use; move to Vercel Pro or EFL hosting before any business use.

## How it works: one agent per hat a credit manager wears

A **supervisor** walks every file through the hats in order, times each step and logs it
(the "How the file moved through the hats" strip on each report).

| Stage | Hat | Agent | What it does |
|---|---|---|---|
| Before | Receiver | Document reader | Identifies each file and extracts fields (Gemini, or demo reader) |
| Before | Verifier | Source checks | PAN, GST + filings, Udyam, MCA, penny drop, courts, **live bureau**, **Account Aggregator**; live data replaces uploads, mismatches = possible forgery |
| Before | Checker | KYC & identity | Formats, checksums, names consistent across documents, vintage |
| During | **Investigator** | Background & network | People map (applicant, directors, partners, key persons) → PEP / sanctions / defaulter / disqualified screening → their other companies (group risk, **link to the installer**) → online presence and premises → news. Every item carries its source link. Only credit- and AML-relevant facts: never religion, caste, health, family life or political opinions. |
| During | Bureau reader | Bureau | Score, DPD, bad accounts, enquiries, EMIs |
| During | Asset judge | Solar asset | Fair price, BOM, sizing, savings, roof rights, real borrower stake, margin round-trip |
| During | Banker | Bank statement | Bounces, hidden EMIs, cash, balances, window dressing, GST vs bank |
| During | Analyst | Financials | Profit, trend, leverage, DSCR with new EMI |
| After | Gatekeeper | Checklist | What's missing or unreadable |
| After | Decision-maker | Policy engine | Rules → recommendation; **score → grade A–E → rate from pricing grid**; deviations; **who must approve** (delegation of authority, PEP needs senior approval) |
| After | Writer | Credit memo | Draft CAM; recommendation and numbers come from the rules, never the AI |
| After | Sales coordinator | Sales liaison | Tracks every requested document (requested → received), WhatsApp / email the list, sales upload page; each upload **re-runs every hat** as a new version |

The decision itself is deterministic: same file, same answer, every flag cites a rule id.

## Run it

```bash
pip install -r requirements-dev.txt
python samples/make_samples.py          # four fictional loan files
uvicorn app.web:app --reload            # open http://localhost:8000
python -m pytest -q                     # 44 tests
```

Without a Gemini key the app runs in **demo mode** and reads only the demo text formats in `samples/`.
To read real PDFs and photos, copy `.env.example` to `.env` and set either:

- `GEMINI_API_KEY` (testing with dummy data only), or
- `GOOGLE_GENAI_USE_VERTEXAI=true` + `GOOGLE_CLOUD_PROJECT` in **EFL's own** Google Cloud project,
  region `asia-south1` (the route for real customer data, once compliance approves).

Login is off by default. Set `MCM_REQUIRE_LOGIN=true` and `MCM_BASIC_AUTH="name:password,..."` to require one (use EFL SSO for production).

## Source checks: how they connect

`MCM_SOURCES` picks where the checks go:

| Setting | What answers | Use |
|---|---|---|
| `mock` (default) | Built-in fictional data for the four samples | Demo. Reports carry a TEST banner and a condition to re-run on live sources. |
| `gateway` | Any HTTP service speaking the contract in `app/integrations/gateway.py` | **Recommended for EFL.** EFL IT runs one internal gateway that holds all vendor keys and maps each vendor to 8 simple endpoints. Set `MCM_GATEWAY_URL`, `MCM_GATEWAY_KEY`, and `MCM_GATEWAY_LIVE=true` only when it's real. |
| `vendor` | Direct vendor calls from `app/integrations/vendor_template.py` | If there's no gateway: fill in each vendor's endpoints from its docs. |
| `offline` | Nothing (format checks only) | |

Optional: `MCM_WEB_RESEARCH=gemini` sends online-presence and news checks to Gemini with Google Search
(`app/integrations/web_research.py`, not yet run against the live API: test on dummy names first).
PEP, sanctions and defaulter screening must come from a licensed screening provider, not web search.

The built-in test gateway runs at `/mock-gateway` (key `test-key`), so you can try the real HTTP path today:
`MCM_SOURCES=gateway MCM_GATEWAY_URL=http://localhost:8000/mock-gateway MCM_GATEWAY_KEY=test-key uvicorn app.web:app`.
Set `MCM_ENABLE_MOCK_GATEWAY=false` in production.

What EFL must supply to go live:

| Check | Typically from | Needed |
|---|---|---|
| PAN, GSTIN + filings, Udyam, MCA, penny drop, court records, director network | EFL's KYC/verification vendor (one vendor usually covers all of these) | Sandbox + production keys, API docs |
| PEP, sanctions, wilful-defaulter screening, adverse media | EFL's AML screening provider (often the same KYC vendor) | Keys, API docs |
| Bureau pull | EFL's own CIBIL / Experian / CRIF membership | API access from EFL IT; borrower consent captured in the application (`bureau_consent_ref`) |
| Account Aggregator | EFL's AA set-up (as data receiver, via its technology provider) | Consent flow; consent id in the application (`aa_consent_handle`) |

Safety built in: a check that fails, times out or has no data is marked **not verified** (amber, with a
condition), never passed. A wrong key is caught and flagged. Account numbers are masked in reports.

## Making it EFL's

1. **Policy:** EFL credit replaces every number and rule in `policy/solar_rooftop_v0.yaml`, including the
   grading scorecard, pricing grid and delegation-of-authority table, sets
   `placeholder: false`, and signs off the version. No code change needed for threshold changes.
2. **Back-test:** run 20–50 past files (anonymised, with the real decision) and compare. Tune rules until
   disagreements are explainable.
3. **APIs:** implement `ProviderVerifier` in `app/verifiers.py` with EFL's contracted vendors
   (PAN/GSTIN/Udyam/MCA/penny-drop, EFL's bureau membership, Account Aggregator). Sandbox first.
4. **Shadow pilot:** run alongside credit managers for 4–6 weeks. The home page tracks how often the
   human agreed with the AI.

## Data and safety

- Customer data must stay in EFL-controlled infrastructure. No personal API keys with real data.
- PAN is masked in the memo; Aadhaar is stored as last 4 digits only.
- Each run is saved in `runs/` (JSON) with document hashes, policy version and model, for audit.
  Move this to EFL's database with access controls and retention rules before going live.
- The AI recommends; EFL's sanctioning authority decides.

## Files

```
app/agents/      sources, kyc, investigator, bureau, solar, banking, financials, checklist, supervisor
app/integrations/  data-source interface, gateway client, test gateway, vendor template
app/reader.py    document reader (Gemini + demo reader)
app/policy.py    rules engine
app/orchestrator.py  supervisor: hats in order, trace, versions, document requests, human decisions
app/web.py       web app + JSON API (/api/cases)
policy/          credit policy (YAML)
samples/         fictional loan files and their generator
tests/           unit, end-to-end and web tests
```
