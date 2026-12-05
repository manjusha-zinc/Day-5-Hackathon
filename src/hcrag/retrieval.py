"""Hybrid retrieval: entity linking + dense entry points -> RRF -> 1-3 hop traversal ->
top-K edge pruning (token optimization #1)."""
import re
from collections import deque
from .ingest import Graph, vector_search, nid
from . import tokens


def link_entities(g: Graph, query: str):
    q = " " + re.sub(r"[^a-z0-9.\- ]", " ", query.lower()) + " "
    hits = []
    names = {g.nodes[i]["label"].lower(): i for i in g.nodes}
    names.update({a: c for a, c in g.alias.items() for a in [a.replace("_", " ")]})
    for name, i in sorted(names.items(), key=lambda x: -len(x[0])):
        if f" {name} " in q or (len(name) > 3 and f" {name}s " in q):
            if i not in hits: hits.append(i)
    return hits


def seed_entities(g: Graph, query: str, rrf_k: int, n=3):
    """RRF over (dense entity rank) and (graph degree centrality rank), plus exact links."""
    dense = [k.split(":", 1)[1] for k, _ in vector_search(g, query, "entity:", 10)]
    cent = sorted(g.nodes, key=lambda i: -len(g.adj[i]))
    score = {}
    for rank, i in enumerate(dense):
        score[i] = score.get(i, 0) + 1 / (rrf_k + rank + 1)
    for rank, i in enumerate(cent[:20]):
        if i in score: score[i] += 1 / (rrf_k + rank + 1)
    linked = link_entities(g, query)
    ranked = sorted(score, key=lambda i: -score[i])
    seeds = linked + [i for i in ranked if i not in linked]
    return linked if linked else seeds[:n]


def traverse(g: Graph, seeds, max_hops: int):
    """BFS over undirected typed edges, returns {edge_id: (hop, seed)}."""
    found = {}
    for s in seeds:
        seen, dq = {s}, deque([(s, 0)])
        while dq:
            node, d = dq.popleft()
            if d >= max_hops: continue
            for e in g.adj[node]:
                ed = g.edges[e]
                nxt = ed["tail"] if ed["head"] == node else ed["head"]
                if e not in found or found[e][0] > d + 1:
                    found[e] = (d + 1, s)
                if nxt not in seen:
                    seen.add(nxt); dq.append((nxt, d + 1))
    return found


def prune(g: Graph, found, top_k: int):
    """Top-K highest-weight edges per seed; weight decays 15%/hop; duplicates removed."""
    by_seed = {}
    for e, (hop, s) in found.items():
        by_seed.setdefault(s, []).append((g.edges[e]["weight"] * (0.85 ** (hop - 1)), e))
    keep = []
    for s, lst in by_seed.items():
        for _, e in sorted(lst, reverse=True)[:top_k]:
            if e not in keep: keep.append(e)
    return keep


def triple_text(g: Graph, e):
    ed = g.edges[e]
    return f"{g.nodes[ed['head']]['label']} {ed['rel']} {g.nodes[ed['tail']]['label']} [Source: {ed['doc']} | {e}]"


def context_tokens(g: Graph, edge_ids):
    return sum(tokens.count(triple_text(g, e)) for e in edge_ids)


def naive_context_tokens(g: Graph, found):
    """Baseline = un-pruned neighbourhood + the full parent chunks they came from."""
    chunks = {g.edges[e]["chunk"] for e in found}
    return sum(g.chunks[c]["tokens"] for c in chunks) + context_tokens(g, list(found))
