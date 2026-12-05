"""KPI evaluation on data/eval_cases.json -> reports/kpi_report.json.
Recall = fraction of expected facts present in the retrieved context;
multi-hop accuracy = cases (hops>=2) where ALL expected facts appear in the answer."""
import json, os, sys, time
os.environ["HCRAG_TRACE_FILE"] = "0"
from pathlib import Path
from hcrag import runtime as rt
from hcrag.workflow import ask

root = Path(__file__).resolve().parents[1]
cases = json.load(open(root / "data/eval_cases.json"))
rec, mh, lat, red, faith, rows = [], [], [], [], [], []
for c in cases:
    t = time.perf_counter(); r = ask(c["q"]); ms = (time.perf_counter() - t) * 1000
    text = r["answer"].lower()
    hit = [e for e in c["expect"] if e.lower() in text]
    recall = len(hit) / len(c["expect"])
    rec.append(recall); lat.append(ms); faith.append(r["faithfulness"])
    if r["tokens"].get("naive") and not r["cache_hit"]: red.append(r["tokens"]["reduction_pct"])
    if c["hops"] >= 2: mh.append(recall == 1.0)
    rows.append(dict(q=c["q"], recall=round(recall, 2), missing=[e for e in c["expect"] if e not in hit], ms=round(ms, 2)))
lat.sort()
rep = dict(cases=len(cases), context_recall=round(sum(rec) / len(rec), 3), multihop_accuracy=round(sum(mh) / len(mh), 3),
           faithfulness=round(sum(faith) / len(faith), 3), p95_ms_single_thread=round(lat[int(.95 * (len(lat) - 1))], 2),
           token_reduction_pct=round(sum(red) / len(red), 1),
           targets=dict(recall=0.90, faithfulness=0.95, multihop=0.88, p95_ms=2500, token_reduction=40),
           note="Small synthetic corpus (illustrative); load-test P95 must be measured against the deployed endpoint.",
           rows=rows)
(root / "reports").mkdir(exist_ok=True)
json.dump(rep, open(root / "reports/kpi_report.json", "w"), indent=1)
print(json.dumps({k: v for k, v in rep.items() if k != "rows"}, indent=1))
for r in rows:
    if r["missing"]: print("MISS", r)
