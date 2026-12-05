"""The 6 mandatory hyperparameters (spec §4), overridable via env vars (HCRAG_*)."""
import os
from dataclasses import dataclass, asdict


def _f(name, default, cast=float):
    return cast(os.getenv(f"HCRAG_{name.upper()}", default))


@dataclass
class Hyper:
    chunk_tokens: int = 500          # 1. semantic chunk size
    chunk_overlap: int = 50          #    ... and overlap
    max_hops: int = 2                # 2. traversal radius (1-3, SRE throttles to 1)
    top_k_edges: int = 15            # 3. pruning: top-K edges per seed entity
    rrf_k: int = 60                  # 4. RRF smoothing constant
    synth_temperature: float = 0.0   # 5. synthesis temperature
    extract_temperature: float = 0.1 #    triple-extraction temperature
    cache_threshold: float = 0.94    # 6. semantic cache cosine threshold

    @classmethod
    def load(cls):
        d = cls()
        for k, v in asdict(d).items():
            setattr(d, k, _f(k, v, type(v)))
        d.max_hops = max(1, min(3, d.max_hops))
        return d

    def as_dict(self):
        return asdict(self)


# SRE thresholds
P95_LIMIT_MS = float(os.getenv("HCRAG_P95_LIMIT_MS", 2500))
BREAKER_ERRORS = int(os.getenv("HCRAG_BREAKER_ERRORS", 5))
BREAKER_COOLDOWN_S = float(os.getenv("HCRAG_BREAKER_COOLDOWN_S", 15))
INFLIGHT_THROTTLE = int(os.getenv("HCRAG_INFLIGHT_THROTTLE", 64))
EMBED_DIM = 256
