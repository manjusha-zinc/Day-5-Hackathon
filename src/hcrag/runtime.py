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
