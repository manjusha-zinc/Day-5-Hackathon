"""Step 6 adapters: Azure Blob (raw docs + graph snapshot) and Cosmos DB (edges/vectors,
partition key /hospital_tenant_id). Active only when AZURE_STORAGE_CONNECTION_STRING /
COSMOS_URL+COSMOS_KEY are set and the azure SDKs are installed. UNTESTED against live Azure."""
import json, os


def blob_upload_snapshot(g, name="graph_snapshot.json", container="graph"):
    cs = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if not cs: return False
    from azure.storage.blob import BlobServiceClient
    from .ingest import snapshot
    import tempfile
    with tempfile.NamedTemporaryFile("w+", suffix=".json") as f:
        snapshot(g, f.name); f.seek(0)
        BlobServiceClient.from_connection_string(cs).get_blob_client(container, name).upload_blob(f.read(), overwrite=True)
    return True


def cosmos_upsert_graph(g, tenant="hospital-001", db="hcrag", container="graph"):
    url, key = os.getenv("COSMOS_URL"), os.getenv("COSMOS_KEY")
    if not (url and key): return 0
    from azure.cosmos import CosmosClient, PartitionKey
    c = CosmosClient(url, key).create_database_if_not_exists(db).create_container_if_not_exists(
        container, partition_key=PartitionKey(path="/hospital_tenant_id"))
    n = 0
    for i, nd in g.nodes.items():
        c.upsert_item(dict(id=f"n:{i}", hospital_tenant_id=tenant, kind="node", label=nd["label"], type=nd["type"],
                           vector=g.vec[f"entity:{i}"].tolist())); n += 1
    for e, ed in g.edges.items():
        c.upsert_item(dict(id=f"e:{e}", hospital_tenant_id=tenant, kind="edge", **ed)); n += 1
    return n
