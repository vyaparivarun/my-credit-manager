"""The one interface every data source implements.

All checks return plain dicts in the shapes below, whichever vendor answers.
Swapping vendors means writing a new adapter, never changing the agents.

  pan_verify(pan, name)          -> {status: valid|invalid|not_found, name_on_record, name_match: bool,
                                     holder_type, aadhaar_seeded: bool}
  gst_details(gstin)             -> {status: Active|Cancelled|Suspended|not_found, legal_name, trade_name,
                                     registration_date, state, filings: [{period YYYY-MM, return_type, status: filed|not_filed, delay_days}]}
  udyam_verify(udyam)            -> {status: valid|not_found, enterprise_name, category, incorporation_date}
  mca_company(cin, pan)          -> {status: Active|Strike Off|Under Liquidation|Dormant|not_found, cin, name, incorporation_date,
                                     paid_up_capital, last_agm_date, directors: [{din, name, disqualified: bool}],
                                     charges: [{holder, amount, status: open|satisfied, created_on}]}
  penny_drop(account, ifsc, name) -> {account_exists: bool, name_at_bank, name_match: bool, bank}
  court_search(name, pan, state) -> {cases: [{court, case_no, case_type, nature, party_role: petitioner|respondent|accused,
                                     status: pending|disposed, filing_year, counterparty}]}
  bureau_pull(pan, name, consent_ref, bureau) -> same fields as an uploaded bureau report (see reader.FIELD_SPECS)
  aa_fetch(pan, consent_handle, months) -> same fields as an uploaded bank statement

  Investigator checks:
  director_network(name, din, pan) -> {companies: [{name, id (CIN/LLPIN), status, role, since, flags: [str]}]}
  screen_party(name, pan, kind)    -> {pep: {is_pep, relation: self|relative|associate, position, since, source},
                                     sanctions: [{list, match_score}], wilful_defaulter: bool, rbi_caution_list: bool,
                                     disqualified_director: bool}
  web_presence(name, address, state) -> {website: {found, url, domain_age_years}, maps: {found, category,
                                     premises: industrial|commercial|residential|unknown, address_match, rating_count},
                                     social: [{platform, url}]}
  adverse_media(name, context)     -> {articles: [{title, publisher, date, url, category: fraud|default|raid|regulatory|
                                     dispute|positive|other, summary}]}

Any check may return {"status": "unavailable", "reason": ...} when the source has no answer
(e.g. no test data, vendor down). Agents treat that as "not verified", never as a pass.
"""
from __future__ import annotations

from typing import Protocol


class SourceError(RuntimeError):
    """Raised when a source call fails (network, auth, vendor error)."""


class DataSources(Protocol):
    name: str
    live: bool   # True only for real vendors with real data

    def pan_verify(self, pan: str, name: str | None) -> dict: ...
    def gst_details(self, gstin: str) -> dict: ...
    def udyam_verify(self, udyam: str) -> dict: ...
    def mca_company(self, cin: str | None, pan: str | None) -> dict: ...
    def penny_drop(self, account: str, ifsc: str, name: str | None) -> dict: ...
    def court_search(self, name: str, pan: str | None, state: str | None) -> dict: ...
    def bureau_pull(self, pan: str, name: str | None, consent_ref: str, bureau: str = "CIBIL") -> dict: ...
    def aa_fetch(self, pan: str, consent_handle: str, months: int = 12) -> dict: ...
    def director_network(self, name: str, din: str | None = None, pan: str | None = None) -> dict: ...
    def screen_party(self, name: str, pan: str | None = None, kind: str = "person") -> dict: ...
    def web_presence(self, name: str, address: str | None = None, state: str | None = None) -> dict: ...
    def adverse_media(self, name: str, context: str | None = None) -> dict: ...


UNAVAILABLE = {"status": "unavailable", "reason": "no data"}
