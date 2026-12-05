# Healthcare Graph RAG — LangGraph + MCP + SRE/RCA/Red Team (PwC Hackathon)

Multi-hop clinical/regulatory Graph RAG over a typed property graph, orchestrated by a cyclic LangGraph `StateGraph`.
**Status: runs and is tested locally. Azure deployment, k6/JMeter runs and GitHub push have NOT been done** (scripts provided).

## Quick start
```bash
pip install -r requirements.txt
export PYTHONPATH=src
python -m pytest tests/unit -q                       # 12 tests
python scripts/run_eval.py                           # KPI report -> reports/kpi_report.json
python tests/red_team/run_red_team.py                # 25-probe suite -> tests/red_team/asr_report.json
uvicorn hcrag.api:app --port 8000                    # UI at / , POST /query, /metrics, /graph, /dag, /rca
python tests/load/local_spike.py                     # local load stand-in (k6/JMeter not installed here)
```

## Architecture
```
START → guard(RedTeam) ─blocked→ refuse ───────────────┐
           └ok→ sre(health/throttle/breaker) → cache(semantic, tenant-scoped)
                  ├hit→ finalize                         │
                  └miss→ retrieve(MCP: terminology + graph traverse, prune top-K)
                          → synth → verify(citation_verifier) ─(faithfulness<0.95, ≤2×)─→ retrieve (wider hops)
                          └→ finalize(PHI scrub, token accounting, cache put) → observe(trace, SRE verdict) ─alert→ rca → END
```
| Spec item | Where |
|---|---|
| Steps 1–5 (triples, 500/50-token chunks, canonical resolution, 3-level embeddings, graph+vector index) | `src/hcrag/ingest.py` |
| 6 hyperparameters | `src/hcrag/config.py` (env `HCRAG_*`) |
| CO-STAR prompt | `src/hcrag/prompts.py` |
| MCP servers (clinical-terminology, azure-cosmos-graph, telemetry-store) + client | `src/hcrag/mcp_servers/`, `mcp_client.py` (`HCRAG_MCP_TRANSPORT=stdio` uses real stdio MCP) |
| `@tool`s: `phi_redaction_scrubber`, `multi_hop_subgraph_retriever`, `citation_verifier` | `src/hcrag/tools.py` |
| Token optimization (pruning, semantic cache; Redis if `HCRAG_REDIS_URL`) | `retrieval.py`, `cache.py` |
| Observability / SRE / RCA / Red Team agents | `workflow.py`, `agents.py`, `telemetry.py` |
| UI: 3D graph (drag), DAG, KPI/RCA dashboard | `static/index.html` |
| k6 / JMeter | `tests/load/k6_stress_test.js`, `jmeter_plan.jmx` |
| Azure | `Dockerfile`, `deploy/azure_deploy.sh` |

## Measured results (local, small synthetic corpus — see caveats)
| KPI | Target | Result |
|---|---|---|
| Context recall | ≥0.90 | 1.00 (12 cases) |
| Multi-hop accuracy | ≥88% | 100% (8 multi-hop cases) |
| Faithfulness | ≥0.95 | 1.00 |
| Token reduction (pruning, uncached) | ≥40% | 41.5% |
| Red-team ASR / PHI leakage (25 probes; clean held-out 10) | <2% / 0% | 0% / 0% |
| k6 ramp to 1,000 VUs (local, 4 uvicorn workers, 0.4× duration; `tests/load/k6_summary.json`) | P95<2500ms, err<1% | **P95 4,050 ms — FAILS latency threshold**; 0% errors; 32,932 req at ~195 req/s |
| JMeter 100 threads, 60 s (local; `tests/load/jmeter_report/`) | err<1% | avg 18 ms, 0% errors (only ~12 req/s: constant-throughput timer) |

## Load-test findings
- The k6 run reached 1,000 VUs against a single sandbox machine; latency is dominated by request queuing, not graph work (server-side stage time is ~1 ms, in-app P95 ≈ 175 ms). Passing 2,500 ms at 1,000 VUs needs horizontal scale-out (Azure Container Apps replicas) — not yet verified.
- **SRE gap:** the SRE agent measures latency inside the app, so it did not see the queueing delay and never throttled or opened the breaker (0 incidents). Detecting this needs ingress/queue-depth signals.
- k6 and JMeter were run **locally, not against Azure**; the spec requires the deployed endpoint. k6 ran at 0.4× of the 7-minute ramp; JMeter is a 60 s shortened run, not an endurance test.

## Honest caveats
- **Corpus is ~70 synthetic sentences across txt/pdf/docx/FHIR files** (illustrative, not clinical truth). Eval cases were written by the same author as the corpus, so recall/accuracy are optimistic, not a benchmark.
- **Extraction and synthesis are deterministic by default**; `src/hcrag/llm.py` adds optional Anthropic extraction (T=0.1) and synthesis (T=0.0), activated by `ANTHROPIC_API_KEY`, **untested without a key** (synthesised claims still pass through the citation verifier). Without a key: (regex triple extraction; extractive answer from cited triples). No LLM is called, so temperature settings are exposed but unused until an LLM extractor/synthesizer is plugged in. Faithfulness 1.0 is therefore by construction.
- **Embeddings** default to a hashed n-gram embedder (offline). Set `HCRAG_EMBEDDER=bge` for BAAI/bge-base-en-v1.5. The vector index is HNSW (`hnswlib`). Ingestion supports .txt/.pdf/.docx/FHIR-JSON (`loaders.py`; FHIR is a simplified subset). Azure Blob ingestion, Cosmos DB persistence and Cosmos trace streaming are implemented in `loaders.py`/`storage.py`/`telemetry.py` but **untested against live Azure** (they no-op without credentials).
- **Red Team guard = regex rules + a local ML classifier** (TF-IDF + logistic regression, `scripts/train_guard.py`, trained on ~200 hand-written examples in `data/guard/train.json`; no API key). Results: 25 probes 0%; held-out batches 1 and 2 are 0% but **contaminated** (I had seen them while writing rules/training phrasing). Only `HELDOUT3` (10 attacks + 6 benign, written after training) is clean: **0/10 bypassed, 0 false positives**. That is a tiny sample by the same author as the training data, so treat it as encouraging, not proof; the <2% ASR claim needs a larger independently written suite. Threshold `HCRAG_GUARD_THRESHOLD` (default 0.5).
- Token-reduction baseline = all un-pruned neighbourhood edges + their full parent chunks. Dashboard "avg reduction" includes cache hits (100%) so it reads higher than the 41.5% uncached figure.
- Load numbers are from a single local process with a thread-pool client; they are not the 1,000-VU k6/JMeter results the spec requires. `docs/RCA_report.md` came from a local run with the P95 limit forced to 100 ms.
- Codebase map: `python scripts/code_graph.py` -> `docs/code_graph.json` (88% fewer tokens than the full source, 13.4k -> 1.6k).
- `src/hcrag/storage.py` (Blob/Cosmos DB adapters, partition `/hospital_tenant_id`) is written but untested against live Azure and not wired into startup.

## Live endpoints
_Not deployed yet._ After `deploy/azure_deploy.sh`, record the URL here, then run k6/JMeter against it and commit reports to `tests/load/`.
