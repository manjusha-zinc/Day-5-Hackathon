"""mcp-telemetry-store (stdio): incident & metric querying."""
from mcp.server.fastmcp import FastMCP
from ..runtime import TELEMETRY
from . import impl

mcp = FastMCP("mcp-telemetry-store")


@mcp.tool()
def query_metrics() -> dict:
    """Rolling P95, cache-hit ratio, token reduction, faithfulness."""
    return impl.query_metrics(TELEMETRY)


@mcp.tool()
def query_incidents(limit: int = 10) -> list:
    """Most recent SRE/RCA incidents."""
    return impl.query_incidents(TELEMETRY, limit)


if __name__ == "__main__":
    mcp.run()
