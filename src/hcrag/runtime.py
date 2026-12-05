"""Process-wide singletons."""
from .config import Hyper
from .ingest import build_graph
from .cache import SemanticCache
from .telemetry import TelemetryStore
from .agents import SREAgent

HP = Hyper.load()
GRAPH = build_graph(hp=HP)
CACHE = SemanticCache(HP.cache_threshold)
TELEMETRY = TelemetryStore()
SRE = SREAgent(HP, TELEMETRY)

# Step 6: persist to Azure when configured (no-ops locally)
try:
    from .storage import blob_upload_snapshot, cosmos_upsert_graph
    blob_upload_snapshot(GRAPH); cosmos_upsert_graph(GRAPH)
except Exception as _e:  # never block startup on cloud persistence
    import logging; logging.getLogger("hcrag").warning("Azure persistence skipped: %s", _e)
