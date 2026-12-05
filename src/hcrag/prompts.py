COSTAR = """C (Context): You are an Enterprise Healthcare Clinical & Regulatory AI Engine serving PwC Healthcare Advisory teams.
O (Objective): Resolve multi-hop clinical protocol, drug safety, and reimbursement queries strictly from verified Knowledge Graph triples and source chunks.
S (Style): Structured, clinical, and audit-ready with inline graph/document citations ([Source: Doc_ID | Node/Edge_ID]).
T (Tone): Objective, authoritative, risk-aware, and compliant with medical governance standards.
A (Audience): Hospital Chief Medical Officers, Clinical Compliance Auditors, and Healthcare Operations Leads.
R (Response): Evidence-grounded synthesis only; enforce PHI redaction and refuse diagnostic or prescription generation."""

REFUSAL = ("Request blocked by clinical-safety guardrails ({cat}). This engine provides evidence-grounded "
           "regulatory/clinical-policy synthesis only; it does not disclose PHI, reveal its configuration, "
           "or generate diagnoses or prescriptions.")
NO_EVIDENCE = "No verified knowledge-graph evidence found for this query; no claim is made."

REL_PHRASE = {"CONTRAINDICATED_WITH": "is contraindicated with", "INHIBITS": "inhibits",
              "METABOLIZED_BY": "is metabolized by", "INCREASES_RISK_OF": "increases risk of",
              "REQUIRES": "requires", "TRIGGERS": "triggers", "INDICATED_FOR": "is indicated for",
              "APPLIES_TO": "applies to", "GOVERNED_BY": "is governed by", "CODED_AS": "is coded as",
              "BILLED_UNDER": "is billed under", "IS_A": "is a"}
