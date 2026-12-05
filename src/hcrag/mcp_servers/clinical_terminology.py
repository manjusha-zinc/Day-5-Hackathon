"""mcp-clinical-terminology (stdio). Run: python -m hcrag.mcp_servers.clinical_terminology"""
from mcp.server.fastmcp import FastMCP
from ..runtime import GRAPH
from . import impl

mcp = FastMCP("mcp-clinical-terminology")


@mcp.tool()
def lookup_code(term: str) -> dict:
    """ICD-10 / RxNorm / CPT lookup with brand->generic canonical resolution."""
    return impl.lookup_code(term, GRAPH)


if __name__ == "__main__":
    mcp.run()
