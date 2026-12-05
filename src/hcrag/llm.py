"""Optional LLM hooks (Anthropic). Active only if ANTHROPIC_API_KEY is set and the `anthropic`
package is installed; otherwise every function is a no-op and the deterministic path is used.
UNTESTED without a key. Temperatures follow the spec: extraction 0.1, synthesis 0.0.
Synthesised claims are still gated by tools.verify_claim, so unsupported text is dropped."""
import json, os

MODEL = os.getenv("HCRAG_LLM_MODEL", "claude-sonnet-5-5")
ENABLED = bool(os.getenv("ANTHROPIC_API_KEY"))
_client = None


def _call(system, user, temperature, max_tokens=700):
    global _client
    if _client is None:
        import anthropic; _client = anthropic.Anthropic()
    r = _client.messages.create(model=MODEL, max_tokens=max_tokens, temperature=temperature, system=system,
                                messages=[{"role": "user", "content": user}])
    return r.content[0].text


def extract_triple(sentence, temperature):
    if not ENABLED: return None
    try:
        out = _call('Extract ONE (head, relation, tail) triple from the clinical sentence. relation must be an UPPER_SNAKE edge type. '
                    'Reply with JSON {"head":..,"relation":..,"tail":..} or {} if none.', sentence, temperature, 120)
        d = json.loads(out)
        return (d["head"], d["relation"], d["tail"]) if d.get("head") else None
    except Exception:
        return None


def synthesize(query, context, costar, temperature):
    """Returns list of cited claim strings, or None (-> deterministic synthesis)."""
    if not ENABLED: return None
    try:
        out = _call(costar + '\nReply ONLY with a JSON list of short claims. Each claim must end with the exact citation '
                    '[Source: Doc_ID | Edge_ID] copied from a context triple and mention both entities of that triple.',
                    f"Question: {query}\nContext triples:\n" + "\n".join(context), temperature)
        claims = json.loads(out)
        return [c for c in claims if isinstance(c, str)]
    except Exception:
        return None
