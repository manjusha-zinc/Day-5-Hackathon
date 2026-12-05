from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import runtime as rt
from .workflow import ask, APP
from .agents import rca_report

app = FastAPI(title="Healthcare Graph RAG")
STATIC = Path(__file__).resolve().parents[2] / "static"


class Q(BaseModel):
    query: str
    tenant: str = "hospital-001"


@app.post("/query")
def query(q: Q):
    return ask(q.query, q.tenant)


@app.get("/health")
def health():
    return dict(status="ok", cache=rt.CACHE.backend, graph=rt.GRAPH.stats(), circuit=rt.SRE.status()["state"])


@app.get("/metrics")
def metrics():
    return dict(summary=rt.TELEMETRY.summary(), sre=rt.SRE.status(), hyperparameters=rt.HP.as_dict(),
                incidents=[{k: v for k, v in i.items() if k != 'detail'} for i in rt.TELEMETRY.incidents[-10:]])


@app.get("/graph")
def graph():
    g = rt.GRAPH
    return dict(nodes=[dict(id=i, label=n["label"], type=n["type"], community=g.community[i]) for i, n in g.nodes.items()],
                edges=[dict(id=e, source=d["head"], target=d["tail"], rel=d["rel"]) for e, d in g.edges.items()])


@app.get("/dag")
def dag():
    d = APP.get_graph()
    return dict(nodes=[n for n in d.nodes], edges=[dict(source=e.source, target=e.target, conditional=e.conditional) for e in d.edges])


@app.get("/rca", response_class=PlainTextResponse)
def rca():
    """Latest SRE-triggered RCA (captured at incident time); live snapshot if none yet."""
    inc = rt.TELEMETRY.incidents
    return inc[-1]["detail"] if inc else rca_report("manual", rt.TELEMETRY, rt.SRE)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
