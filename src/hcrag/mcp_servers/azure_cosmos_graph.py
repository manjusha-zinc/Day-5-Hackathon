"""mcp-azure-cosmos-graph (stdio). Local property-graph backend; swap `impl.graph_traverse`
for Cosmos DB Gremlin (g.V(seed).repeat(both()).times(hops)) when COSMOS_* are configured."""
from mcp.server.fastmcp import FastMCP
from ..runtime import GRAPH
from . import impl

mcp = FastMCP("mcp-azure-cosmos-graph")


@mcp.tool()
def subgraph_traverse(seeds: list[str], hops: int = 2) -> dict:
    """Traverse the typed-edge graph 1-3 hops from the seed entities."""
    return impl.graph_traverse(GRAPH, seeds, hops)


if __name__ == "__main__":
    mcp.run()
