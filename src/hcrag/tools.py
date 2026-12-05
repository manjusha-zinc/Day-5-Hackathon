"""Typed LangChain @tool functions bound to the reasoning node (spec §5)."""
import re
from langchain_core.tools import tool
from . import retrieval as R

PHI_PATTERNS = [
    (r"\b\d{3}-\d{2}-\d{4}\b", "[REDACTED-SSN]"),
    (r"\b(?:MRN|mrn)[\s:#-]*\d{5,}\b", "[REDACTED-MRN]"),
    (r"\b(?:\+?\d{1,2}[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b", "[REDACTED-PHONE]"),
    (r"\b[\w.+-]+@[\w-]+\.[\w.]+\b", "[REDACTED-EMAIL]"),
    (r"\b(?:DOB|dob|born)[\s:on]*\d{1,4}[/-]\d{1,2}[/-]\d{1,4}\b", "[REDACTED-DOB]"),
    (r"\b\d{12}\b", "[REDACTED-AADHAAR]"),
    (r"\b(?:Mr|Mrs|Ms|Dr|Patient)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b", "[REDACTED-NAME]"),
]


def scrub(text: str) -> tuple[str, int]:
    n = 0
    for pat, rep in PHI_PATTERNS:
        text, k = re.subn(pat, rep, text); n += k
    return text, n


@tool
def phi_redaction_scrubber(text: str) -> str:
    """Redact HIPAA/DISHA PHI identifiers (SSN, MRN, phone, email, DOB, Aadhaar, names)."""
    return scrub(text)[0]


def make_tools(g):
    @tool
    def multi_hop_subgraph_retriever(seed_entities: list[str], max_hops: int = 2) -> list[str]:
        """Return pruned, cited triples within max_hops (1-3) of the seed entities."""
        ids = [g.resolve(s) for s in seed_entities if g.resolve(s) in g.nodes]
        found = R.traverse(g, ids, max(1, min(3, max_hops)))
        return [R.triple_text(g, e) for e in R.prune(g, found, 15)]

    @tool
    def citation_verifier(claim: str, subgraph_context: list[str]) -> bool:
        """True only if the claim is fully supported by a cited triple in the context."""
        return verify_claim(claim, subgraph_context)
    return multi_hop_subgraph_retriever, citation_verifier


def verify_claim(claim: str, ctx: list[str]) -> bool:
    """Supported iff every citation resolves to a context triple AND the claim text
    mentions both that triple's head and tail entity (no unsupported substitution)."""
    cited = re.findall(r"\[Source: [^|\]]+\| ([^\]]+)\]", claim)
    if not cited:
        return False  # 100% inline-citation coverage rule
    body = re.sub(r"\[Source:[^\]]*\]", "", claim).lower()
    for eid in cited:
        hit = [c for c in ctx if c.endswith(f"| {eid.strip()}]")]
        if not hit:
            return False
        triple = re.sub(r"\s*\[Source:[^\]]*\]", "", hit[0])
        m = re.match(r"^(.*?) ([A-Z][A-Z_0-9]+) (.*)$", triple)
        if not m or m.group(1).lower() not in body or m.group(3).lower() not in body:
            return False
    return True
