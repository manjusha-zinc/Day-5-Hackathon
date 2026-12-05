"""Pipeline steps 1-5: ingest -> triples -> entity-aware chunking -> canonical
resolution -> multi-granularity embeddings -> property graph + vector index."""
import json, re, glob, os
from collections import defaultdict
from pathlib import Path
import numpy as np
from .config import Hyper
from .embed import embed
from . import tokens

# Step 1: rule-based extractor (deterministic; temperature N/A). An LLM extractor
# (temperature=Hyper.extract_temperature) can be swapped in via extract_triples_llm.
PATTERNS = [
    (r"^(.+?) is also known as (.+?)\.$", "ALIAS_OF"),
    (r"^(.+?) is metabolized by (.+?)\.$", "METABOLIZED_BY"),
    (r"^(.+?) is contraindicated with (.+?)\.$", "CONTRAINDICATED_WITH"),
    (r"^(.+?) increases risk of (.+?)\.$", "INCREASES_RISK_OF"),
    (r"^(.+?) is indicated for (.+?)\.$", "INDICATED_FOR"),
    (r"^(.+?) is coded as (.+?)\.$", "CODED_AS"),
    (r"^(.+?) is billed under (.+?)\.$", "BILLED_UNDER"),
    (r"^(.+?) is governed by (.+?)\.$", "GOVERNED_BY"),
    (r"^(.+?) is a (.+?)\.$", "IS_A"),
    (r"^(.+?) inhibits (.+?)\.$", "INHIBITS"),
    (r"^(.+?) requires (.+?)\.$", "REQUIRES"),
    (r"^(.+?) require (.+?)\.$", "REQUIRES"),
    (r"^(.+?) triggers (.+?)\.$", "TRIGGERS"),
    (r"^(.+?) applies to (.+?)\.$", "APPLIES_TO"),
]
REL_WEIGHT = {"CONTRAINDICATED_WITH": 1.0, "INHIBITS": .9, "METABOLIZED_BY": .9, "INCREASES_RISK_OF": .9,
              "REQUIRES": .85, "TRIGGERS": .8, "INDICATED_FOR": .7, "APPLIES_TO": .7, "GOVERNED_BY": .7,
              "CODED_AS": .6, "BILLED_UNDER": .6, "IS_A": .4, "ALIAS_OF": .3}


def extract_triples(sentence: str):
    for pat, rel in PATTERNS:
        m = re.match(pat, sentence.strip())
        if m:
            return m.group(1), rel, m.group(2)
    return None


def nid(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


class Graph:
    def __init__(self):
        self.nodes = {}          # id -> {label, aliases, desc, type}
        self.edges = {}          # edge_id -> {head, rel, tail, weight, doc, chunk}
        self.adj = defaultdict(set)
        self.chunks = {}         # chunk_id -> {doc, section, text, tokens, entities}
        self.entity_chunks = defaultdict(set)
        self.alias = {}          # normalized alias -> canonical node id
        self.vec = {}            # key "entity:<id>"/"chunk:<id>"/"community:<n>" -> vector
        self.community = {}      # node -> community id
        self.community_summary = {}

    # canonical resolution (Step 3)
    def resolve(self, name: str) -> str:
        return self.alias.get(nid(name), nid(name))

    def add_edge(self, h, rel, t, doc, chunk):
        h, t = self.resolve(h), self.resolve(t)
        eid = f"E{len(self.edges) + 1:03d}"
        self.edges[eid] = dict(head=h, rel=rel, tail=t, weight=REL_WEIGHT.get(rel, .5), doc=doc, chunk=chunk)
        self.adj[h].add(eid); self.adj[t].add(eid)
        return eid

    def stats(self):
        return dict(nodes=len(self.nodes), edges=len(self.edges), chunks=len(self.chunks),
                    communities=len(set(self.community.values())), vectors=len(self.vec))


def chunk_document(doc_id: str, text: str, hp: Hyper):
    """Step 2: header-preserving, sentence-aligned ~chunk_tokens chunks with overlap."""
    chunks, section, cur, cur_toks = [], "", [], 0
    sents = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            section = line.lstrip("# ").strip(); continue
        if line:
            sents.append((section, line))

    def flush():
        if cur:
            sec = cur[0][0]
            body = " ".join(s for _, s in cur)
            chunks.append((sec, f"[{sec}] {body}"))
    for sec, s in sents:
        n = tokens.count(s)
        if cur and (cur_toks + n > hp.chunk_tokens or cur[0][0] != sec):
            flush()
            # overlap: carry trailing sentences totalling <= overlap tokens (same section only)
            keep, k = [], 0
            for item in reversed(cur):
                c = tokens.count(item[1])
                if item[0] != sec or k + c > hp.chunk_overlap:
                    break
                keep.insert(0, item); k += c
            cur, cur_toks = keep, k
        cur.append((sec, s)); cur_toks += n
    flush()
    return [(f"{doc_id}#C{i}", sec, body) for i, (sec, body) in enumerate(chunks)]


def build_graph(corpus_dir=None, hp: Hyper | None = None) -> Graph:
    hp = hp or Hyper.load()
    corpus_dir = corpus_dir or str(Path(__file__).resolve().parents[2] / "data" / "corpus")
    g = Graph()
    raw = []  # (doc, chunk_id, sentence)
    from .loaders import load_dir, download_blob_corpus
    corpus_dir = download_blob_corpus() or corpus_dir  # Azure Blob when configured
    for doc, text in load_dir(corpus_dir):
        for cid, sec, body in chunk_document(doc, text, hp):
            g.chunks[cid] = dict(doc=doc, section=sec, text=body, tokens=tokens.count(body), entities=set())
            for s in re.split(r"(?<=\.)\s+(?=[A-Z])", body.split("] ", 1)[1]):
                raw.append((doc, cid, s))
    from . import llm
    triples = [(d, c, extract_triples(s) or llm.extract_triple(s, hp.extract_temperature)) for d, c, s in raw]
    triples = [(d, c, t) for d, c, t in triples if t]
    # canonical entity resolution first so aliases collapse before edges are built
    for d, c, (h, r, t) in triples:
        if r == "ALIAS_OF":
            g.alias[nid(t)] = nid(h)
            g.nodes.setdefault(nid(h), dict(label=h, aliases=set(), type="entity"))["aliases"].add(t)
    seen = set()
    for d, c, (h, r, t) in triples:
        if r == "ALIAS_OF":
            continue
        key = (g.resolve(h), r, g.resolve(t))
        if key in seen:
            continue  # duplicate triple elimination
        seen.add(key)
        eid = g.add_edge(h, r, t, d, c)
        for n in (h, t):
            i = g.resolve(n)
            g.nodes.setdefault(i, dict(label=n, aliases=set(), type="entity"))
            g.chunks[c]["entities"].add(i); g.entity_chunks[i].add(c)
    for i, n in g.nodes.items():
        if re.search(r"ICD-10|CPT", n["label"]) or re.fullmatch(r"[A-Z]\d{2}\.?\d*|\d{5}", n["label"]):
            n["type"] = "code"
    # Step 4: multi-granularity embeddings
    for i, n in g.nodes.items():
        desc = f"{n['label']} {' '.join(n['aliases'])} " + " ".join(
            f"{g.edges[e]['rel']} {g.nodes.get(g.edges[e]['tail'], {}).get('label', '')}" for e in g.adj[i])
        n["desc"] = desc
        g.vec[f"entity:{i}"] = embed(desc)
    for cid, c in g.chunks.items():
        g.vec[f"chunk:{cid}"] = embed(c["text"])
    _communities(g)
    _build_hnsw(g)
    return g


def _build_hnsw(g: Graph):
    """HNSW ANN index per granularity (entity/chunk/community)."""
    import hnswlib
    g.hnsw = {}
    for pre in ("entity:", "chunk:", "community:"):
        keys = [k for k in g.vec if k.startswith(pre)]
        if not keys: continue
        ix = hnswlib.Index(space="cosine", dim=len(g.vec[keys[0]]))
        ix.init_index(max_elements=len(keys), ef_construction=200, M=16, random_seed=7)
        ix.add_items([g.vec[k] for k in keys], list(range(len(keys))))
        ix.set_ef(max(50, len(keys)))
        g.hnsw[pre] = (ix, keys)


def _communities(g: Graph):
    """Connected-component communities with summary embeddings (hierarchical level)."""
    seen, cid = set(), 0
    for start in g.nodes:
        if start in seen:
            continue
        stack, comp = [start], []
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x); comp.append(x)
            for e in g.adj[x]:
                stack += [g.edges[e]["head"], g.edges[e]["tail"]]
        for x in comp:
            g.community[x] = cid
        g.community_summary[cid] = "Community: " + ", ".join(g.nodes[x]["label"] for x in comp[:12])
        g.vec[f"community:{cid}"] = embed(g.community_summary[cid])
        cid += 1


def vector_search(g: Graph, query: str, prefix="entity:", k=5):
    """HNSW ANN search (hnswlib); exact cosine scan as fallback."""
    q = embed(query)
    if getattr(g, "hnsw", None) and prefix in g.hnsw:
        ix, keys = g.hnsw[prefix]
        labels, dist = ix.knn_query(q, k=min(k, len(keys)))
        return [(keys[int(i)], 1 - float(d)) for i, d in zip(labels[0], dist[0])]
    scored = [(key, float(q @ v)) for key, v in g.vec.items() if key.startswith(prefix)]
    return sorted(scored, key=lambda x: -x[1])[:k]


def snapshot(g: Graph, path):
    json.dump(dict(nodes={k: {**v, "aliases": sorted(v["aliases"])} for k, v in g.nodes.items()},
                   edges=g.edges, stats=g.stats()), open(path, "w"), indent=1)
