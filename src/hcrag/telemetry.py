"""Shared telemetry store (JSONL locally; Cosmos DB / Azure Monitor when configured)."""
import json, os, threading, time, queue
from collections import deque
from pathlib import Path

LOG = Path(os.getenv("HCRAG_TELEMETRY", Path(__file__).resolve().parents[2] / "reports" / "traces.jsonl"))


class TelemetryStore:
    def __init__(self):
        self.traces = deque(maxlen=5000)
        self.incidents = []
        self.q = queue.Queue()
        threading.Thread(target=self._writer, daemon=True).start()  # asynchronous sink

    def _writer(self):
        while True:
            rec = self.q.get()
            self._cosmos(rec)
            try:
                LOG.parent.mkdir(exist_ok=True)
                with open(LOG, "a") as f: f.write(json.dumps(rec) + "\n")
            except Exception:
                pass

    def _cosmos(self, rec):
        """Stream traces to Cosmos DB (container `traces`, pk /hospital_tenant_id) when COSMOS_URL/KEY set. UNTESTED live."""
        import os
        if not (os.getenv("COSMOS_URL") and os.getenv("COSMOS_KEY")): return
        try:
            if not hasattr(self, "_cc"):
                from azure.cosmos import CosmosClient, PartitionKey
                self._cc = CosmosClient(os.environ["COSMOS_URL"], os.environ["COSMOS_KEY"]).create_database_if_not_exists("hcrag") \
                    .create_container_if_not_exists("traces", partition_key=PartitionKey(path="/hospital_tenant_id"))
            self._cc.upsert_item({**rec, "id": rec["request_id"], "hospital_tenant_id": rec.get("tenant", "na")})
        except Exception:
            pass

    def record(self, rec):
        self.traces.append(rec)
        if os.getenv("HCRAG_TRACE_FILE", "1") == "1": self.q.put(rec)

    def incident(self, kind, detail):
        i = dict(id=f"INC-{len(self.incidents) + 1:04d}", ts=time.time(), kind=kind, detail=detail)
        self.incidents.append(i); return i

    def p95(self, n=200):
        v = sorted(t["latency_ms"] for t in list(self.traces)[-n:] if not t.get("cache_hit"))
        return v[int(0.95 * (len(v) - 1))] if v else 0.0

    def summary(self):
        t = list(self.traces)
        if not t: return dict(queries=0)
        n = len(t)
        sv = [x["token_reduction_pct"] for x in t if x.get("token_reduction_pct") is not None]
        return dict(queries=n, p95_ms=round(self.p95(), 2),
                    cache_hit_ratio=round(sum(1 for x in t if x.get("cache_hit")) / n, 3),
                    blocked=sum(1 for x in t if x.get("blocked")),
                    avg_token_reduction_pct=round(sum(sv) / len(sv), 1) if sv else 0,
                    avg_faithfulness=round(sum(x.get("faithfulness", 1) for x in t if not x.get("blocked")) / max(1, sum(1 for x in t if not x.get("blocked"))), 3),
                    errors=sum(1 for x in t if x.get("error")), incidents=len(self.incidents))
