"""Step 4 embeddings. BAAI/bge-base-en-v1.5 when HCRAG_EMBEDDER=bge (needs
sentence-transformers); otherwise a deterministic hashed char-n-gram embedder so the
system runs offline with zero downloads."""
import hashlib, os, re
import numpy as np
from .config import EMBED_DIM

_bge = None


def _hash_embed(text: str) -> np.ndarray:
    v = np.zeros(EMBED_DIM, dtype=np.float32)
    t = " " + re.sub(r"[^a-z0-9. ]", " ", text.lower()) + " "
    grams = [t[i:i + 3] for i in range(len(t) - 2)] + t.split()
    for g in grams:
        h = int(hashlib.md5(g.encode()).hexdigest(), 16)
        v[h % EMBED_DIM] += 1.0 if (h >> 64) & 1 else -1.0
    n = np.linalg.norm(v)
    return v / n if n else v


def embed(text: str) -> np.ndarray:
    global _bge
    if os.getenv("HCRAG_EMBEDDER") == "bge":
        if _bge is None:
            from sentence_transformers import SentenceTransformer
            _bge = SentenceTransformer("BAAI/bge-base-en-v1.5")
        return _bge.encode(text, normalize_embeddings=True).astype(np.float32)
    return _hash_embed(text)
