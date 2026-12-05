"""Tool implementations shared by the MCP servers (stdio) and the in-process client."""
import re
from .. import retrieval as R

TERMS = {  # ICD-10 / RxNorm / CPT reference (illustrative)
    "warfarin": ("RxNorm", "11289"), "fluconazole": ("RxNorm", "4450"), "simvastatin": ("RxNorm", "36567"),
    "clarithromycin": ("RxNorm", "21212"), "metformin": ("RxNorm", "6809"), "apixaban": ("RxNorm", "1364430"),
    "chronic kidney disease": ("ICD-10", "N18.3"), "atrial fibrillation": ("ICD-10", "I48.91"),
    "rhabdomyolysis": ("ICD-10", "M62.82"), "severe renal impairment": ("ICD-10", "N17.9"),
    "inr monitoring": ("CPT", "85610"),
}


def lookup_code(term, graph):
    nid = graph.resolve(term)
    label = graph.nodes.get(nid, {}).get("label", term)
    sys_, code = TERMS.get(label.lower(), (None, None))
    return dict(query=term, canonical_id=nid, canonical_label=label, system=sys_, code=code)


def graph_traverse(graph, seeds, hops):
    ids = [graph.resolve(s) for s in seeds if graph.resolve(s) in graph.nodes]
    found = R.traverse(graph, ids, max(1, min(3, int(hops))))
    return dict(edges={e: dict(graph.edges[e], hop=h, seed=sd) for e, (h, sd) in found.items()})


def query_metrics(tm):
    return tm.summary()


def query_incidents(tm, limit=10):
    return tm.incidents[-limit:]
