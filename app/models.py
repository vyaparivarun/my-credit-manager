"""Shared data models for My Credit Manager."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class DocType(str, Enum):
    LOAN_APPLICATION = "loan_application"
    PAN_CARD = "pan_card"
    AADHAAR = "aadhaar"
    GST_CERTIFICATE = "gst_certificate"
    UDYAM = "udyam"
    BANK_STATEMENT = "bank_statement"
    BUREAU_REPORT = "bureau_report"
    FINANCIALS = "financials"
    GST_RETURNS = "gst_returns"
    SOLAR_QUOTATION = "solar_quotation"
    ELECTRICITY_BILL = "electricity_bill"
    PROPERTY_PROOF = "property_proof"
    MARGIN_RECEIPT = "margin_receipt"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    GREEN = "green"        # positive signal
    INFO = "info"          # neutral fact worth showing
    AMBER = "amber"        # condition / needs attention
    RED = "red"            # serious; needs deviation approval
    CRITICAL = "critical"  # policy decline / likely fraud


class Document(BaseModel):
    filename: str
    doc_type: DocType = DocType.UNKNOWN
    fields: dict[str, Any] = Field(default_factory=dict)
    sha256: str = ""
    read_by: str = "offline"          # "gemini" or "offline"
    confidence: float = 1.0
    notes: list[str] = Field(default_factory=list)
    superseded_by: str = ""        # set when a live source (bureau API / AA) replaces this upload


class Finding(BaseModel):
    agent: str
    code: str                 # stable reason code, e.g. BUR_DPD_12M
    severity: Severity
    title: str
    detail: str = ""
    evidence: list[str] = Field(default_factory=list)  # "doc_type.field" or filenames


class AgentReport(BaseModel):
    agent: str
    stage: str = ""        # before | during | after
    hat: str = ""          # the credit manager's hat this agent wears
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    missing_docs: list[str] = Field(default_factory=list)


class Recommendation(str, Enum):
    APPROVE = "APPROVE"
    APPROVE_WITH_CONDITIONS = "APPROVE_WITH_CONDITIONS"
    REFER = "REFER_FOR_DEVIATION"
    PENDING_DOCS = "PENDING_DOCUMENTS"
    DECLINE = "DECLINE"


class PolicyHit(BaseModel):
    rule_id: str
    outcome: str          # decline | refer | condition | pass
    message: str
    source_finding: str = ""


class Decision(BaseModel):
    recommendation: Recommendation
    policy_version: str
    hits: list[PolicyHit] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    requested_amount: float | None = None
    recommended_amount: float | None = None
    reasons: list[str] = Field(default_factory=list)
    # decision hat
    score: int | None = None
    grade: str | None = None
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    proposed_rate: float | None = None
    deviations: list[str] = Field(default_factory=list)
    approving_authority: str | None = None


class HumanDecision(BaseModel):
    reviewer: str
    decision: str            # approve | approve_with_conditions | decline | return_to_sales
    notes: str = ""
    agrees_with_ai: bool | None = None
    at: str = ""


class TraceStep(BaseModel):
    stage: str
    hat: str
    agent: str
    ms: int
    summary: str = ""
    flags: dict[str, int] = Field(default_factory=dict)


class DocRequest(BaseModel):
    item: str
    status: str = "requested"        # requested | received
    requested_at: str = ""
    received_at: str | None = None
    pre_disbursal: bool = False


class CaseRun(BaseModel):
    run_id: str
    created_at: str
    product: str
    mode: str                      # gemini | offline
    sources: str = "none"          # which data sources answered the checks
    sources_live: bool = False
    model: str | None = None
    documents: list[Document]
    reports: list[AgentReport]
    decision: Decision
    missing_docs: list[str]
    cam_markdown: str
    human: list[HumanDecision] = Field(default_factory=list)
    # supervisor + sales liaison
    version: int = 1
    parent_run_id: str | None = None
    trace: list[TraceStep] = Field(default_factory=list)
    requests: list[DocRequest] = Field(default_factory=list)
    sales_message: str = ""
