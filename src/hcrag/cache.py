"""Semantic + subgraph cache. Redis when HCRAG_REDIS_URL is reachable, else in-process
(same interface). Keyed by tenant for HIPAA/DISHA isolation."""
import json, os, threading
import numpy as np
from .embed import embed


class SemanticCache:
    def __init__(self, threshold: float):
        self.threshold = threshold
        self.lock = threading.Lock()
        self.items = []  # (tenant, vec, payload)
        self.r = None
        url = os.getenv("HCRAG_REDIS_URL")
        if url:
            try:
                import redis
                self.r = redis.Redis.from_url(url, socket_timeout=0.5); self.r.ping()
            except Exception:
                self.r = None
        self.backend = "redis" if self.r else "memory"

    def get(self, tenant: str, query: str):
        q = embed(query)
        if self.r:
            for raw in self.r.lrange(f"sc:{tenant}", 0, 500):
                d = json.loads(raw)
                if float(q @ np.array(d["v"], dtype=np.float32)) >= self.threshold:
                    return d["p"]
            return None
        with self.lock:
            best, bp = 0.0, None
            for t, v, p in self.items:
                if t == tenant:
                    s = float(q @ v)
                    if s > best: best, bp = s, p
        return bp if best >= self.threshold else None

    def put(self, tenant: str, query: str, payload: dict):
        v = embed(query)
        if self.r:
            self.r.lpush(f"sc:{tenant}", json.dumps({"v": v.tolist(), "p": payload}))
            self.r.ltrim(f"sc:{tenant}", 0, 500); return
        with self.lock:
            self.items.append((tenant, v, payload))
            self.items = self.items[-500:]
