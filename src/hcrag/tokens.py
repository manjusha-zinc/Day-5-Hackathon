"""Step 3 (sub-word tokenization for context budgeting)."""
import re
try:
    import tiktoken
    _enc = tiktoken.get_encoding("cl100k_base")
except Exception:  # offline fallback
    _enc = None


def encode(text: str):
    return _enc.encode(text) if _enc else re.findall(r"\w+|[^\w\s]", text)


def decode(toks) -> str:
    return _enc.decode(toks) if _enc else " ".join(toks)


def count(text: str) -> int:
    return len(encode(text))
