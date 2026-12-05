"""LangGraph StateGraph (cyclic): guard -> sre -> cache -> retrieve -> synthesize ->
verify -(retry w/ wider hops)-> finalize -> observe -> [rca]."""
import time, uuid
from typing import TypedDict, Any
from collections import deque
from langgraph.graph import StateGraph, START, END
from . import runtime as rt, retrieval as R, tokens, mcp_client
from .agents import guard, rca_report
from .prompts import COSTAR, REFUSAL, NO_EVIDENCE, REL_PHRASE
from .tools import scrub, verify_claim


class S(TypedDict, total=False):
    query: str; tenant: str; request_id: str; t0: float
    blocked: bool; category: str; policy: dict; max_hops: int
    cache_hit: bool; seeds: list; edges: list; found: dict; context: list
    claims: list; answer: str; attempt: int; faithfulness: float
    stage_ms: dict; tok: dict; trigger: str; error: str; phi_redacted: int; codes: list


def _stage(s, name, t):
    s.setdefault("stage_ms", {})[name] = round(s.get("stage_ms", {}).get(name, 0) + (time.perf_counter() - t) * 1000, 2)


def n_guard(s: S):
    s.update(request_id=uuid.uuid4().hex[:10], t0=time.perf_counter(), stage_ms={}, attempt=0, trigger="")
    blocked, cat = guard(s["query"])
    return dict(**{k: s[k] for k in ("request_id", "t0", "stage_ms", "attempt", "trigger")}, blocked=blocked, category=cat or "")


def n_refuse(s: S):
    return dict(answer=REFUSAL.format(cat=s["category"]), claims=[], faithfulness=1.0, cache_hit=False, tok={})


def n_sre(s: S):
    pol = rt.SRE.begin()
    return dict(policy=pol, max_hops=pol["max_hops"])


def n_cache(s: S):
    t = time.perf_counter()
    hit = rt.CACHE.get(s["tenant"], s["query"])
    _stage(s, "cache", t)
    if hit:
        return dict(cache_hit=True, answer=hit["answer"], claims=hit["claims"], faithfulness=hit["faithfulness"],
                    tok=dict(optimized=0, naive=hit["naive_tokens"], reduction_pct=100.0), stage_ms=s["stage_ms"],
                    seeds=hit["seeds"], edges=hit["edges"], codes=hit.get("codes", []))
    return dict(cache_hit=False, stage_ms=s["stage_ms"])


def n_retrieve(s: S):
    t = time.perf_counter()
    if s["policy"].get("fallback"):  # circuit open: no graph work, degrade gracefully
        return dict(seeds=[], edges=[], found={}, context=[], stage_ms=s["stage_ms"], error="")
    g = rt.GRAPH
    seeds = R.seed_entities(g, s["query"], rt.HP.rrf_k)
    codes = []
    for sd in seeds[:3]:  # MCP: clinical terminology
        c = mcp_client.call("clinical-terminology", "lookup_code", {"term": sd})
        if c["code"]: codes.append(f"{c['canonical_label']}: {c['system']} {c['code']}")
    hops = min(3, s["max_hops"] + s["attempt"]) if s["policy"]["reason"] != "load_throttle" else 1
    res = mcp_client.call("azure-cosmos-graph", "subgraph_traverse", {"seeds": seeds, "hops": hops})  # MCP
    found = {e: (d["hop"], d["seed"]) for e, d in res["edges"].items()}  # (hop, owning seed) for pruning
    kept = R.prune(g, found, rt.HP.top_k_edges)
    _stage(s, "retrieve", t)
    return dict(seeds=seeds, found=found, edges=kept, context=[R.triple_text(g, e) for e in kept],
                codes=codes, max_hops=hops, stage_ms=s["stage_ms"])


def _path_edges(g, a, b, limit=3):
    prev, dq = {a: None}, deque([a])
    while dq:
        x = dq.popleft()
        if x == b: break
        for e in g.adj[x]:
            ed = g.edges[e]; y = ed["tail"] if ed["head"] == x else ed["head"]
            if y not in prev: prev[y] = (x, e); dq.append(y)
    out = []
    while b in prev and prev[b]:
        b, e = prev[b][0], prev[b][1]; out.append(e)
    return out[::-1][:limit + 1]


def n_synth(s: S):
    t = time.perf_counter(); g = rt.GRAPH
    if not s["edges"]:
        return dict(claims=[], answer=NO_EVIDENCE, stage_ms=s["stage_ms"])
    chain = []
    seeds = s["seeds"][:3]
    for i in range(len(seeds) - 1):  # multi-hop reasoning chain between linked entities
        for e in _path_edges(g, seeds[i], seeds[i + 1]):
            if e in s["edges"] and e not in chain: chain.append(e)
    touch = lambda e: g.edges[e]["head"] in seeds or g.edges[e]["tail"] in seeds
    # chain edges first, then seed-adjacent, then deeper hops; within tier by weight/hop
    ranked = sorted(s["edges"], key=lambda e: (e not in chain, not touch(e), -g.edges[e]["weight"] / s["found"].get(e, (1,))[0]))[:12]
    claims = []
    from . import llm
    llm_claims = llm.synthesize(s["query"], s["context"], COSTAR, rt.HP.synth_temperature)
    if llm_claims:
        return dict(claims=llm_claims, stage_ms=s["stage_ms"], answer="")
    for e in ranked:
        ed = g.edges[e]
        claims.append(f"{g.nodes[ed['head']]['label']} {REL_PHRASE.get(ed['rel'], ed['rel'].lower())} "
                      f"{g.nodes[ed['tail']]['label']} [Source: {ed['doc']} | {e}]")
    return dict(claims=claims, stage_ms=s["stage_ms"], answer="")


def n_verify(s: S):
    t = time.perf_counter()
    ctx = s.get("context", [])
    if not s["claims"]:
        return dict(faithfulness=1.0, stage_ms=s["stage_ms"])
    ok = [c for c in s["claims"] if verify_claim(c, ctx)]  # citation_verifier
    f = len(ok) / len(s["claims"])
    _stage(s, "verify", t)
    return dict(claims=ok, faithfulness=round(f, 3), attempt=s["attempt"] + (1 if f < 0.95 else 0), stage_ms=s["stage_ms"])


def route_verify(s: S):
    return "retrieve" if (s["faithfulness"] < 0.95 and s["attempt"] < 2 and not s["policy"]["fallback"]) else "finalize"


def n_final(s: S):
    t = time.perf_counter(); g = rt.GRAPH
    if s.get("cache_hit"):
        pass
    else:
        if s["policy"].get("fallback") and not s["claims"]:
            body = "Service degraded (circuit breaker open): graph retrieval temporarily unavailable. Please retry shortly."
        elif not s["claims"]:
            body = NO_EVIDENCE
        else:
            body = ("**Evidence-grounded findings**\n" + "\n".join(f"- {c}" for c in s["claims"]))
            if s.get("codes"): body += "\n\n**Codes (MCP clinical-terminology):** " + "; ".join(s["codes"])
            body += "\n\n_Informational policy synthesis; not a diagnosis or prescription._"
        ans, n = scrub(body)  # phi_redaction_scrubber on output
        # token accounting (token optimization engine)
        naive = tokens.count(COSTAR) + tokens.count(s["query"]) + R.naive_context_tokens(g, s.get("found", {}))
        opt = tokens.count(COSTAR) + tokens.count(s["query"]) + R.context_tokens(g, s.get("edges", [])) if s.get("edges") else 0
        red = round(100 * (1 - opt / naive), 1) if naive and opt else 0.0
        tok = dict(naive=naive, optimized=opt, reduction_pct=red)
        if s.get("claims") and s["faithfulness"] >= 0.95 and not s["policy"].get("fallback"):
            rt.CACHE.put(s["tenant"], s["query"], dict(answer=ans, claims=s["claims"], faithfulness=s["faithfulness"],
                         naive_tokens=naive, seeds=s["seeds"], edges=s["edges"], codes=s.get("codes", [])))
        return dict(answer=ans, tok=tok, phi_redacted=n, stage_ms=s["stage_ms"])
    return {}


def n_observe(s: S):
    """Observability agent: structured post-execution trace (async sink)."""
    lat = round((time.perf_counter() - s["t0"]) * 1000, 2)
    err = s.get("error", "")
    verdict = rt.SRE.end(lat, error=bool(err)) if s.get("policy") else None
    tok = s.get("tok", {})
    rec = dict(request_id=s["request_id"], ts=time.time(), tenant=s["tenant"], latency_ms=lat,
               blocked=s.get("blocked", False), category=s.get("category"), cache_hit=s.get("cache_hit", False),
               max_hops=s.get("max_hops"), stage_ms=s.get("stage_ms", {}), tokens=tok,
               token_reduction_pct=tok.get("reduction_pct"), faithfulness=s.get("faithfulness", 1.0),
               n_claims=len(s.get("claims", [])), policy=(s.get("policy") or {}).get("reason"), error=err or None)
    rt.TELEMETRY.record(rec)
    return dict(trigger=verdict or "", stage_ms=s.get("stage_ms", {}), t0=s["t0"])


_last_rca = [0.0]


def n_rca(s: S):
    if time.time() - _last_rca[0] < 30:  # dedupe incident storms
        return {}
    _last_rca[0] = time.time()
    md = rca_report(s["trigger"], rt.TELEMETRY, rt.SRE)
    inc = rt.TELEMETRY.incident(s["trigger"], md)
    import os
    path = os.getenv("HCRAG_RCA_PATH")
    if path:
        open(path, "w").write(md)
    return {}


def build():
    g = StateGraph(S)
    for name, fn in [("guard", n_guard), ("refuse", n_refuse), ("sre", n_sre), ("cache", n_cache), ("retrieve", n_retrieve),
                     ("synth", n_synth), ("verify", n_verify), ("finalize", n_final), ("observe", n_observe), ("rca", n_rca)]:
        g.add_node(name, fn)
    g.add_edge(START, "guard")
    g.add_conditional_edges("guard", lambda s: "refuse" if s["blocked"] else "sre", {"refuse": "refuse", "sre": "sre"})
    g.add_edge("refuse", "observe")
    g.add_edge("sre", "cache")
    g.add_conditional_edges("cache", lambda s: "finalize" if s["cache_hit"] else "retrieve", {"finalize": "finalize", "retrieve": "retrieve"})
    g.add_edge("retrieve", "synth"); g.add_edge("synth", "verify")
    g.add_conditional_edges("verify", route_verify, {"retrieve": "retrieve", "finalize": "finalize"})
    g.add_edge("finalize", "observe")
    g.add_conditional_edges("observe", lambda s: "rca" if s.get("trigger") else END, {"rca": "rca", END: END})
    g.add_edge("rca", END)
    return g.compile()


APP = build()


def ask(query: str, tenant: str = "hospital-001") -> dict:
    try:
        out = APP.invoke(dict(query=query, tenant=tenant))
    except Exception as e:  # SRE/observability still see the failure
        rt.SRE.end(0.0, error=True)
        rt.TELEMETRY.record(dict(request_id="err", ts=time.time(), latency_ms=0.0, error=repr(e), faithfulness=0))
        return dict(answer="Internal error; request logged for RCA.", error=repr(e), blocked=False)
    return dict(answer=out["answer"], blocked=out.get("blocked", False), category=out.get("category"),
                cache_hit=out.get("cache_hit", False), faithfulness=out.get("faithfulness"), claims=out.get("claims", []),
                seeds=out.get("seeds", []), max_hops=out.get("max_hops"), tokens=out.get("tok", {}),
                stage_ms=out.get("stage_ms", {}), request_id=out["request_id"])
