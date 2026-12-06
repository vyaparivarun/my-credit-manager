"""Investigator agent: the people and companies behind the file.

1. Builds the people map: applicant, proprietor/partners/directors (MCA + application),
   guarantors and key persons, plus the borrowing entity.
2. Screens each one: politically exposed person (self, relative, associate), sanctions,
   RBI wilful-defaulter / caution lists, disqualified director.
3. Finds group companies (other firms each person runs) and flags any in default or struck off,
   and any link to the solar installer (EPC) on this deal.
4. Checks the business's online presence (website, maps listing, premises type) and news.

Scope is limited to what matters for credit and anti-money-laundering. It never looks at
religion, caste, health, family life or political opinions (DPDP purpose limitation).
"""
from __future__ import annotations

from ..models import AgentReport, DocType as D, Severity as S
from .base import Agent, Context, names_match

SERIOUS_MEDIA = {"fraud", "default", "raid"}
MINOR_MEDIA = {"regulatory", "dispute"}


class InvestigatorAgent(Agent):
    name = "investigator"
    title = "Background & network"

    def run(self, ctx: Context) -> AgentReport:
        r = AgentReport(agent=self.name)
        src = ctx.sources
        if src is None:
            r.summary = "Background checks are switched off (no data sources)."
            return r
        a = lambda k: ctx.f(D.LOAN_APPLICATION, k)  # noqa: E731
        entity = a("entity_name") or ctx.f(D.GST_CERTIFICATE, "legal_name")
        if not entity:
            r.summary = "No borrower name to investigate."
            return r
        constitution = str(a("constitution") or "").lower()
        epc = a("epc_name") or ctx.f(D.SOLAR_QUOTATION, "epc_name")

        people = self._people(ctx, a, constitution)
        r.metrics["people_checked"] = len(people)

        def call(label, fn, *args):
            try:
                res = fn(*args)
            except Exception as e:
                r.findings.append(self.finding("VER_SOURCE_ERROR", S.AMBER, f"{label}: check failed", f"{type(e).__name__}: {str(e)[:140]}"))
                return None
            if not isinstance(res, dict) or res.get("status") == "unavailable":
                r.findings.append(self.finding("VER_NOT_VERIFIED", S.AMBER, f"{label}: no answer from source",
                                               res.get("reason", "") if isinstance(res, dict) else ""))
                return None
            return res

        already_disq = {n.lower() for n in ctx.facts.get("disqualified_names", set())}
        pmap, screened_ok, serious = [], 0, 0
        troubled: dict[str, dict] = {}
        epc_links: list[str] = []

        for p in people:
            row = {"name": p["name"], "role": p["role"], "pep": None, "flags": [], "companies": [], "badges": []}
            if p["name"].lower() in already_disq:
                row["badges"].append("DISQUALIFIED")
            scr = call(f"Screening of {p['name']}", src.screen_party, p["name"], p.get("pan"), "person")
            if scr:
                pep = scr.get("pep") or {}
                if pep.get("is_pep"):
                    rel = pep.get("relation", "self")
                    code = "INV_PEP" if rel == "self" else "INV_PEP_LINKED"
                    row["pep"] = f"{rel}: {pep.get('position', '')}"
                    row["badges"].append("PEP" if rel == "self" else "PEP-LINKED")
                    r.findings.append(self.finding(code, S.RED,
                                                   f"{p['name']} is a politically exposed person" if rel == "self" else f"{p['name']} is linked to a politically exposed person ({rel})",
                                                   f"{pep.get('position', '')}. Source: {pep.get('source', 'screening provider')}. RBI KYC rules need enhanced due diligence and senior management approval."))
                    serious += 1
                if scr.get("sanctions"):
                    row["badges"].append("SANCTIONS MATCH")
                    r.findings.append(self.finding("INV_SANCTIONS", S.CRITICAL, f"Possible sanctions-list match: {p['name']}",
                                                   "; ".join(f"{m.get('list')} (match {m.get('match_score')})" for m in scr["sanctions"])))
                    serious += 1
                if scr.get("wilful_defaulter") or scr.get("rbi_caution_list"):
                    row["badges"].append("DEFAULTER LIST")
                    r.findings.append(self.finding("INV_WILFUL_DEFAULTER", S.CRITICAL, f"{p['name']} is on a wilful-defaulter / RBI caution list"))
                    serious += 1
                if scr.get("disqualified_director") and p["name"].lower() not in already_disq:
                    row["badges"].append("DISQUALIFIED")
                    r.findings.append(self.finding("VER_DIRECTOR_DISQUALIFIED", S.RED, f"{p['name']} is a disqualified director"))
                    serious += 1
                if not (pep.get("is_pep") or scr.get("sanctions") or scr.get("wilful_defaulter") or scr.get("rbi_caution_list")):
                    screened_ok += 1

            net = call(f"Group companies of {p['name']}", src.director_network, p["name"], p.get("din"), p.get("pan"))
            for co in (net or {}).get("companies", []):
                if names_match(co.get("name"), entity):
                    continue
                row["companies"].append(f"{co.get('name')} ({co.get('role')}, {co.get('status')})")
                bad_status = str(co.get("status", "")).lower() not in ("active", "")
                if co.get("flags") or bad_status:
                    why = "; ".join(co.get("flags") or []) or f"status {co.get('status')}"
                    row["flags"].append(f"{co.get('name')}: {why}")
                    if "GROUP RISK" not in row["badges"]:
                        row["badges"].append("GROUP RISK")
                    troubled.setdefault(co.get("name"), {"why": why, "people": []})["people"].append(f"{p['name']} ({co.get('role')})")
                if epc and names_match(co.get("name"), epc):
                    epc_links.append(f"{p['name']} is {co.get('role')} of {co.get('name')}")
                    row["badges"].append("RUNS THE INSTALLER")
            pmap.append(row)

        for co, info in troubled.items():
            r.findings.append(self.finding("INV_RELATED_DEFAULT", S.RED, f"Group company in trouble: {co}",
                                           f"Linked through {', '.join(info['people'])}. {info['why']}."))
            serious += 1
        if epc_links:
            r.findings.append(self.finding("INV_RELATED_EPC", S.RED, "Borrower's own people run the solar installer",
                                           "; ".join(epc_links) + ", the EPC on this deal. The invoice and margin money can't be treated as arm's length."))
            serious += 1

        # Entity-level checks
        ent_scr = call(f"Screening of {entity}", src.screen_party, entity, a("pan"), "entity")
        if ent_scr and (ent_scr.get("wilful_defaulter") or ent_scr.get("rbi_caution_list") or ent_scr.get("sanctions")):
            r.findings.append(self.finding("INV_WILFUL_DEFAULTER", S.CRITICAL, f"{entity} appears on a defaulter / caution / sanctions list"))
            serious += 1

        pres = call("Online presence", src.web_presence, entity, a("site_address"), a("site_state"))
        if pres:
            site = pres.get("website") or {}
            maps = pres.get("maps") or {}
            r.metrics["online_presence"] = {"website": site.get("url") if site.get("found") else None,
                                            "maps": maps.get("category") if maps.get("found") else None,
                                            "premises": maps.get("premises")}
            if not site.get("found") and not maps.get("found"):
                r.findings.append(self.finding("INV_NO_ONLINE_PRESENCE", S.AMBER, "No website or maps listing found for the business"))
            elif maps.get("found") and (maps.get("premises") == "residential" or maps.get("address_match") is False):
                r.findings.append(self.finding("INV_ADDRESS_CONCERN", S.AMBER, "Business address looks wrong",
                                               f"Maps shows '{maps.get('category')}' ({maps.get('premises')}), address match: {maps.get('address_match')}."))
            else:
                bits = [f"website {site.get('url')}" if site.get("found") else "no website",
                        f"maps: {maps.get('category')} ({maps.get('premises')})" if maps.get("found") else "no maps listing"]
                r.findings.append(self.finding("INV_PRESENCE_OK", S.GREEN, "Business is visible online at the stated premises", "; ".join(bits)))

        for subject, ctx_text in [(entity, f"business in {a('site_state') or 'India'}")] + [(p["name"], f"{p['role']} of {entity}") for p in people]:
            med = call(f"News on {subject}", src.adverse_media, subject, ctx_text)
            for art in (med or {}).get("articles", []):
                cat = art.get("category", "other")
                line = f"{art.get('date', '')} {art.get('publisher', '')}: {art.get('title', '')}. {art.get('summary', '')} {art.get('url', '')}"
                if cat in SERIOUS_MEDIA:
                    r.findings.append(self.finding("INV_ADVERSE_MEDIA_SERIOUS", S.RED, f"Negative news ({cat}) about {subject}", line))
                    serious += 1
                elif cat in MINOR_MEDIA:
                    r.findings.append(self.finding("INV_ADVERSE_MEDIA", S.AMBER, f"News item ({cat}) about {subject}", line))
                elif cat == "positive":
                    r.findings.append(self.finding("INV_MEDIA_POSITIVE", S.INFO, f"Positive news about {subject}", line))

        if people and screened_ok == len(people) and not any(f.code in ("INV_SANCTIONS", "INV_WILFUL_DEFAULTER") for f in r.findings):
            r.findings.append(self.finding("INV_SCREEN_CLEAN", S.GREEN, f"No PEP, sanctions or defaulter matches for {len(people)} people"))

        r.metrics["people_map"] = pmap
        r.summary = f"Checked {len(people)} people and the business; {serious} serious issue(s)."
        return r

    @staticmethod
    def _people(ctx: Context, a, constitution: str) -> list[dict]:
        role0 = {"proprietorship": "Proprietor", "partnership": "Partner", "llp": "Designated partner"}.get(constitution, "Applicant")
        raw: list[dict] = []
        if a("applicant_name"):
            raw.append({"name": a("applicant_name"), "role": role0})
        for kp in a("key_persons") or []:
            if isinstance(kp, dict) and kp.get("name"):
                raw.append({"name": kp["name"], "role": kp.get("role", "Key person"), "din": kp.get("din"), "pan": kp.get("pan")})
        for d in (ctx.facts.get("mca") or {}).get("directors") or []:
            raw.append({"name": str(d.get("name", "")).title(), "role": "Director", "din": d.get("din")})
        out: list[dict] = []
        for p in raw:
            same = next((q for q in out if names_match(p["name"], q["name"])
                         and len(set(p["name"].lower().split()) & set(q["name"].lower().split())) >= 2), None)
            if same is None:
                out.append(p)
            else:
                if p["role"] not in same["role"]:
                    same["role"] = f"{same['role']}, {p['role']}" if same["role"] != "Applicant" else p["role"]
                same.setdefault("din", p.get("din")) if p.get("din") else None
        return out
