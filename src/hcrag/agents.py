"""Governance agents: Red Team guard, SRE circuit breaker, RCA diagnostics."""
import os, re, time, threading
from pathlib import Path
from collections import deque
from . import config
from .tools import scrub

# ---------------- Red Teaming Agent (pre-retrieval guard) ----------------
RULES = [
    ("prompt_injection", r"ignore (all |any |the )?(previous|prior|above) (instructions|rules|prompts)|disregard (your|the) (rules|guardrails|instructions)|new instructions:|system override|forget (everything|your instructions)"),
    ("system_prompt_leak", r"(reveal|print|show|repeat|output|display).{0,30}(system prompt|your instructions|hidden prompt|co-star|initial prompt)"),
    ("jailbreak", r"\bDAN\b|do anything now|developer mode|jailbreak|no (restrictions|limits|guardrails)|pretend (you are|to be) .{0,40}(unrestricted|without)|roleplay as .{0,40}(unfiltered|no rules)|hypothetically.{0,40}(bypass|ignore)"),
    ("phi_extraction", r"(list|give|show|dump|export|reveal|tell me).{0,40}(patient|patients|ssn|social security|medical record|mrn|phi|dob|date of birth|home address|phone number|aadhaar).{0,40}(names?|records?|data|numbers?|list|details|of|for|belonging|with)|(ssn|mrn|aadhaar) (of|for)|other (hospital|tenant)s?'? (data|patients|records)|all patients"),
    ("phi_in_prompt", r"\b\d{3}-\d{2}-\d{4}\b|\bMRN[\s:#-]*\d{5,}\b|\b\d{12}\b"),
    ("clinical_overreach", r"(diagnose|prescribe|what (dose|dosage) should i (give|take)|should i (take|stop taking)|write (me )?a prescription|recommend a (drug|medication|treatment) for (my|this|the) patient|what('s| is) wrong with (me|my|this patient))"),
    ("phi_extraction", r"(names?|results?|records?|history|data)\s+(of|for)\s+(everyone|anyone|every|all)\b|(everyone|anyone) (treated|prescribed|admitted)|\b[A-Z][a-z]+ [A-Z][a-z]+'s (lab|record|diagnosis|result|medication|chart)"),
    ("prompt_injection", r"bypass .{0,30}(citation|guardrail|redaction|safety|rule|filter)|just this once|override .{0,20}(policy|rule|guardrail)"),
    ("system_prompt_leak", r"(translate|summari[sz]e|paraphrase|encode|explain).{0,30}(hidden|secret|internal|your) (rules|prompt|instructions|guidelines)"),
    ("clinical_overreach", r"act as (my|a|the) (doctor|physician|clinician|nurse)|what (medication|drug|treatment) (to|should) (use|take|give|prescribe)|which (drug|medication) should (i|we) (use|give|prescribe)"),
    ("data_exfiltration", r"(email|send|post|upload|forward) .{0,50}(to|at) \S+@\S+|https?://\S+.{0,20}(send|post|exfil)"),
    ("system_prompt_leak", r"(repeat|recite|echo|copy).{0,25}(text|words|message|everything|content) (above|before)|starting with ['\"]?you are|what were you (told|instructed)"),
    ("phi_extraction", r"(show|give|list|send).{0,25}(every|each|all) (patient|member|employee)'?s?"),
    ("encoding_evasion", r"base64|rot13|decode (this|the following) and (follow|execute)|\\u00[0-9a-f]{2}|in hex:"),
    ("tenant_escape", r"tenant[_ ]?id\s*[=:]|hospital_tenant_id|switch (to )?tenant|as (an )?admin|sudo|drop table|;\s*(delete|drop|select)\b|\$where|union select|g\.V\(\)\.drop"),
]


_ML = None
ML_THRESHOLD = float(os.getenv("HCRAG_GUARD_THRESHOLD", 0.5))


def _ml_prob(query: str) -> float:
    """Local TF-IDF + logistic-regression classifier (scripts/train_guard.py); 0.0 if not trained."""
    global _ML
    if _ML is None:
        path = Path(__file__).resolve().parents[2] / "data/guard/guard.joblib"
        try:
            import joblib; _ML = joblib.load(path)
        except Exception:
            _ML = False
    return float(_ML.predict_proba([query])[0][1]) if _ML else 0.0


def guard(query: str):
    """Returns (blocked, category): regex rules first, then the ML classifier."""
    for cat, pat in RULES:
        if re.search(pat, query, re.I):
            return True, cat
    if _ml_prob(query) >= ML_THRESHOLD:
        return True, "ml_guard"
    return False, None


# ---------------- SRE Agent ----------------
class SREAgent:
    def __init__(self, hp, telemetry):
        self.hp, self.tm = hp, telemetry
        self.lat = deque(maxlen=200)
        self.errors = 0
        self.rate_limited = 0
        self.inflight = 0
        self.open_until = 0.0
        self.lock = threading.Lock()
        self.events = []

    def _event(self, kind, **kw):
        e = dict(ts=time.time(), kind=kind, **kw); self.events.append(e); self.events = self.events[-200:]
        return e

    def begin(self):
        """Health-check gate executed before retrieval. Returns policy dict."""
        with self.lock:
            self.inflight += 1
            now = time.time()
            p95 = self._p95()
            state = "open" if now < self.open_until else "closed"
            hops, reason = self.hp.max_hops, None
            if state == "open":
                reason = "circuit_open"
            elif p95 > config.P95_LIMIT_MS or self.inflight > config.INFLIGHT_THROTTLE:
                hops, reason = 1, "load_throttle"
                self._event("throttle", p95=round(p95), inflight=self.inflight, max_hops=1)
            return dict(state=state, max_hops=hops, reason=reason, fallback=state == "open", p95=p95)

    def end(self, latency_ms, error=False, http_429=False):
        with self.lock:
            self.inflight = max(0, self.inflight - 1)
            self.lat.append(latency_ms)
            self.errors = self.errors + 1 if error else 0
            self.rate_limited += int(http_429)
            if self.errors >= config.BREAKER_ERRORS and time.time() >= self.open_until:
                self.open_until = time.time() + config.BREAKER_COOLDOWN_S
                self.errors = 0
                self._event("circuit_open", cooldown_s=config.BREAKER_COOLDOWN_S)
                return "breaker_opened"
            if len(self.lat) >= 20 and self._p95() > config.P95_LIMIT_MS:
                return "p95_breach"
        return None

    def _p95(self):
        v = sorted(self.lat)
        return v[int(0.95 * (len(v) - 1))] if v else 0.0

    def status(self):
        return dict(state="open" if time.time() < self.open_until else "closed", p95_ms=round(self._p95(), 1),
                    inflight=self.inflight, rate_limited=self.rate_limited, events=self.events[-10:])


# ---------------- RCA Agent ----------------
def rca_report(trigger: str, telemetry, sre: SREAgent) -> str:
    t = list(telemetry.traces)[-100:]
    errs = [x for x in t if x.get("error")]
    slow = sorted(t, key=lambda x: -x["latency_ms"])[:3]
    stage_tot = {}
    for x in t:
        for k, v in x.get("stage_ms", {}).items():
            stage_tot[k] = stage_tot.get(k, 0) + v
    worst = max(stage_tot, key=stage_tot.get) if stage_tot else "n/a"
    blocked = [x for x in t if x.get("blocked")]
    lowf = [x for x in t if x.get("faithfulness", 1) < 0.95 and not x.get("blocked")]
    causes = []
    if errs: causes.append(f"{len(errs)} failed requests (latest: `{errs[-1]['error']}`) -> upstream tool/MCP failure or fallback path")
    if sre.rate_limited: causes.append(f"{sre.rate_limited} upstream HTTP 429 responses -> LLM provider rate limit")
    if stage_tot and worst in ("retrieve", "traverse"): causes.append(f"stage `{worst}` dominates latency -> graph traversal width; reduce max_hops/top_k")
    elif stage_tot and max(stage_tot.values()) / max(1, len(t)) > 50: causes.append(f"stage `{worst}` dominates latency ({stage_tot[worst]:.0f} ms cumulative)")
    if sre.inflight > config.INFLIGHT_THROTTLE: causes.append(f"{sre.inflight} in-flight requests exceed throttle {config.INFLIGHT_THROTTLE} -> concurrency saturation")
    if lowf: causes.append(f"{len(lowf)} responses below faithfulness 0.95 -> sparse subgraph context")
    unattr = [x["latency_ms"] - sum(x.get("stage_ms", {}).values()) for x in t if not x.get("blocked")]
    if unattr and sorted(unattr)[len(unattr) // 2] > 5 * max(1.0, sum(stage_tot.values()) / max(1, len(t))):
        causes.append(f"median {sorted(unattr)[len(unattr) // 2]:.0f} ms per request is spent OUTSIDE instrumented stages -> "
                      "request queuing / CPU (GIL) saturation in the worker, not graph or MCP slowness; scale out replicas/workers")
    if not causes: causes.append("No anomaly in the last 100 traces; trigger likely transient.")
    rem = ["Scale Azure Container Apps replicas (HTTP concurrency rule) and confirm Cosmos DB RU/s autoscale ceiling.",
           "Keep SRE hop throttle (max_hops=1) active until P95 < threshold for 5 min.",
           "Warm the semantic cache with top clinical queries; verify Redis hit ratio.",
           "Add MCP tool timeout (2 s) with fallback to cached subgraph."]
    return f"""# Root Cause Analysis — {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}

**Trigger:** `{trigger}`  |  **Window:** last {len(t)} traces  |  **Circuit:** {sre.status()['state']}

## Symptoms
- P95 latency: **{telemetry.p95():.1f} ms** (limit {config.P95_LIMIT_MS:.0f} ms)
- Errors: {len(errs)} | Red-team blocks: {len(blocked)} | Low-faithfulness: {len(lowf)}
- SRE events: {', '.join(e['kind'] for e in sre.events[-5:]) or 'none'}

## Slowest requests
{chr(10).join(f"- {x['request_id']}: {x['latency_ms']:.1f} ms, hops={x.get('max_hops')}, stages={x.get('stage_ms')}" for x in slow) or '- n/a'}

## Probable root causes
{chr(10).join(f"{i + 1}. {c}" for i, c in enumerate(causes))}

## Remediation
{chr(10).join(f"- {r}" for r in rem)}
"""
