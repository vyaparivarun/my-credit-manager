from app.agents.base import emi, inr, names_match
from app.verifiers import OfflineVerifier, gstin_checksum_ok, gstin_with_checksum


def test_gstin_checksum_roundtrip():
    g = gstin_with_checksum("24AAKCS4821M1Z")
    assert gstin_checksum_ok(g)
    bad = g[:-1] + ("A" if g[-1] != "A" else "B")
    assert not gstin_checksum_ok(bad)
    assert not gstin_checksum_ok("24AAKCS4821M1Z")  # too short


def test_known_real_format_gstin():
    # Publicly documented example GSTIN format with valid checksum
    assert gstin_checksum_ok("27AAPFU0939F1ZV")


def test_pan_and_holder_type():
    v = OfflineVerifier()
    assert v.verify_pan("AAKCS4821M")["holder_type"] == "company"
    assert v.verify_pan("BKPPP7731Q")["holder_type"] == "individual"
    assert not v.verify_pan("12345")["format_ok"]


def test_emi_matches_standard_formula():
    assert round(emi(100000, 12, 12)) == 8885
    assert emi(0, 12, 12) == 0
    assert round(emi(120000, 0, 12)) == 10000


def test_inr_grouping():
    assert inr(3680000) == "₹36,80,000"
    assert inr(999) == "₹999"
    assert inr(12345678) == "₹1,23,45,678"
    assert inr(None) == "-"


def test_names_match():
    assert names_match("Shree Ambica Polymers Pvt Ltd", "SHREE AMBICA POLYMERS PRIVATE LIMITED")
    assert names_match("Sanjay Patil", "SANJAY RAMESH PATIL")
    assert not names_match("Mehta Textile Processors", "Nilesh Shah")
