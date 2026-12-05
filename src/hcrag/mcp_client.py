"""MCP client. HCRAG_MCP_TRANSPORT=inproc (default; low latency for load tests) calls the
same tool implementations the servers expose; =stdio spawns the real MCP servers."""
import asyncio, os, sys
from . import runtime
from .mcp_servers import impl

TRANSPORT = os.getenv("HCRAG_MCP_TRANSPORT", "inproc")
SERVERS = {"clinical-terminology": "hcrag.mcp_servers.clinical_terminology",
           "azure-cosmos-graph": "hcrag.mcp_servers.azure_cosmos_graph",
           "telemetry-store": "hcrag.mcp_servers.telemetry_store"}


async def _stdio_call(server, tool, args):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable, args=["-m", SERVERS[server]], env={**os.environ})
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool(tool, args)
            return res.structuredContent or res.content


def call(server: str, tool: str, args: dict):
    if TRANSPORT == "stdio":
        return asyncio.run(_stdio_call(server, tool, args))
    g, tm = runtime.GRAPH, runtime.TELEMETRY
    if (server, tool) == ("clinical-terminology", "lookup_code"): return impl.lookup_code(args["term"], g)
    if (server, tool) == ("azure-cosmos-graph", "subgraph_traverse"): return impl.graph_traverse(g, args["seeds"], args.get("hops", 2))
    if (server, tool) == ("telemetry-store", "query_metrics"): return impl.query_metrics(tm)
    if (server, tool) == ("telemetry-store", "query_incidents"): return impl.query_incidents(tm, args.get("limit", 10))
    raise ValueError(f"unknown MCP tool {server}.{tool}")
