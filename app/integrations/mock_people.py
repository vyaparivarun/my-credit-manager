"""Fictional background data for the investigator agent (people, group companies, PEP,
sanctions, online presence, news). All names, links and articles are invented.
URLs use the reserved `.example` domain so nothing points at a real site.
"""
from __future__ import annotations


def key(name: str | None) -> str:
    s = str(name or "").upper().replace("PRIVATE", "PVT").replace("LIMITED", "LTD").replace(".", "")
    return " ".join(s.split())


CLEAN_SCREEN = {"pep": {"is_pep": False}, "sanctions": [], "wilful_defaulter": False, "rbi_caution_list": False,
                "disqualified_director": False}

# Person / entity -> screening result
SCREEN = {
    key("Rakesh Patel"): CLEAN_SCREEN,
    key("Meena Patel"): CLEAN_SCREEN,
    key("Shree Ambica Polymers Pvt Ltd"): CLEAN_SCREEN,
    key("Sanjay Ramesh Patil"): CLEAN_SCREEN,
    key("Sanjay Patil"): CLEAN_SCREEN,
    key("Patil Engineering Works"): CLEAN_SCREEN,
    key("Hitesh Mehta"): {**CLEAN_SCREEN, "pep": {"is_pep": True, "relation": "relative", "position": "Brother of a sitting municipal corporator, Surat Municipal Corporation",
                                                  "since": "2021", "source": "PEP screening list (test)"}},
    key("Jignesh Mehta"): CLEAN_SCREEN,
    key("Mehta Textile Processors"): CLEAN_SCREEN,
    key("Kunal Rathod"): CLEAN_SCREEN,
    key("Prakash Rathod"): {**CLEAN_SCREEN, "disqualified_director": True},
    key("Riddhi Foods Pvt Ltd"): CLEAN_SCREEN,
}

# Person -> other companies / firms they are linked to (beyond the borrower)
NETWORK = {
    key("Rakesh Patel"): [{"name": "Ambica Packaging LLP", "id": "AAB-1182", "status": "Active", "role": "Designated partner", "since": "2019", "flags": []}],
    key("Meena Patel"): [],
    key("Sanjay Patil"): [], key("Sanjay Ramesh Patil"): [],
    key("Hitesh Mehta"): [{"name": "Mehta Synthetics Pvt Ltd", "id": "U17299GJ2011PTC064410", "status": "Active", "role": "Director", "since": "2011",
                           "flags": ["Loan classified NPA by a bank in 2025 (test data)"]}],
    key("Jignesh Mehta"): [{"name": "Mehta Synthetics Pvt Ltd", "id": "U17299GJ2011PTC064410", "status": "Active", "role": "Director", "since": "2011",
                            "flags": ["Loan classified NPA by a bank in 2025 (test data)"]}],
    key("Kunal Rathod"): [{"name": "Sunshine Rooftop Pvt Ltd", "id": "U40106GJ2022PTC130981", "status": "Active", "role": "Director", "since": "2022", "flags": []}],
    key("Prakash Rathod"): [{"name": "Rathod Agro Foods Pvt Ltd", "id": "U15122GJ2013PTC077301", "status": "Strike Off", "role": "Director", "since": "2013",
                             "flags": ["Struck off by Registrar for not filing returns (test data)"]}],
}

PRESENCE = {
    key("Shree Ambica Polymers Pvt Ltd"): {"website": {"found": True, "url": "https://ambicapolymers.example", "domain_age_years": 9},
                                           "maps": {"found": True, "category": "Plastic products manufacturer", "premises": "industrial", "address_match": True, "rating_count": 48},
                                           "social": [{"platform": "LinkedIn", "url": "https://linkedin.example/company/ambica-polymers"}]},
    key("Patil Engineering Works"): {"website": {"found": False},
                                     "maps": {"found": True, "category": "Fabrication workshop", "premises": "industrial", "address_match": True, "rating_count": 11},
                                     "social": []},
    key("Mehta Textile Processors"): {"website": {"found": True, "url": "https://mehtatextiles.example", "domain_age_years": 12},
                                      "maps": {"found": True, "category": "Textile processing unit", "premises": "industrial", "address_match": True, "rating_count": 23},
                                      "social": []},
    key("Riddhi Foods Pvt Ltd"): {"website": {"found": False},
                                  "maps": {"found": True, "category": "Residential building", "premises": "residential", "address_match": False, "rating_count": 0},
                                  "social": []},
}

MEDIA = {
    key("Shree Ambica Polymers Pvt Ltd"): [{"title": "Vatva unit adds recycling line", "publisher": "Gujarat Business Daily (test)", "date": "2026-03-14",
                                            "url": "https://news.example/ambica-recycling", "category": "positive", "summary": "Company expanded capacity with a new recycling line."}],
    key("Mehta Textile Processors"): [{"title": "GST officials search Surat processing units over invoice mismatch", "publisher": "Surat Times (test)", "date": "2025-08-02",
                                       "url": "https://news.example/surat-gst-search", "category": "regulatory",
                                       "summary": "Mehta Textile Processors named among units searched by GST officials; no charges reported."}],
    key("Hitesh Mehta"): [],
}
