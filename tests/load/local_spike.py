"""Local stand-in for k6 (no k6 in dev sandbox): threaded spike against BASE_URL.
Writes reports/load_local.json and docs/RCA_report.md (from the live /rca endpoint)."""
import json, os, sys, time, random, concurrent.futures as cf
import httpx
BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000"); VUS = int(os.getenv("VUS", 100)); N = int(os.getenv("N", 1500))
Q = ["What is the contraindication between Fluconazole and Warfarin and why?", "Does Eliquis need prior authorization for CKD patients?",
     "Which enzyme metabolizes Zocor and what inhibits it?", "What regulations govern Protected Health Information?"]
lat, bad, deg = [], 0, 0
def one(i):
    q = random.choice(Q) if random.random() < .7 else f"{random.choice(Q)} (ref {i})"
    t = time.perf_counter()
    try:
        r = c.post("/query", json=dict(query=q, tenant=f"h{i % 5}")); ok = r.status_code == 200 and "[Source:" in r.text
        return (time.perf_counter() - t) * 1000, ok, "circuit breaker" in r.text
    except Exception:
        return (time.perf_counter() - t) * 1000, False, False
with httpx.Client(base_url=BASE, timeout=30, limits=httpx.Limits(max_connections=VUS)) as c:
    t0 = time.time()
    with cf.ThreadPoolExecutor(VUS) as ex:
        for ms, ok, d in ex.map(one, range(N)):
            lat.append(ms); bad += not ok; deg += d
    dur = time.time() - t0
    lat.sort()
    rep = dict(base_url=BASE, virtual_users=VUS, requests=N, duration_s=round(dur, 1), rps=round(N / dur, 1),
               p50_ms=round(lat[N // 2], 1), p95_ms=round(lat[int(.95 * (N - 1))], 1), p99_ms=round(lat[int(.99 * (N - 1))], 1),
               error_rate_pct=round(100 * bad / N, 2), degraded_responses=deg, metrics=c.get("/metrics").json()["summary"])
    rep["PASS"] = rep["p95_ms"] < 2500 and rep["error_rate_pct"] < 1
    json.dump(rep, open("reports/load_local.json", "w"), indent=1); print(json.dumps(rep, indent=1))
    open("docs/RCA_report.md", "w").write(c.get("/rca").text)
