"""Step 1 loaders: .txt, .pdf, .docx, FHIR/JSON (+ Azure Blob download). All normalise to
'# Header' + one-sentence-per-line text consumed by the chunker/extractor."""
import json, os, re, tempfile
from pathlib import Path


def _join_wrapped(lines):
    """PDF text is hard-wrapped: merge lines into sentences; short un-punctuated lines = headers."""
    out, buf = [], ""
    for ln in (l.strip() for l in lines):
        if not ln:
            continue
        looks_sentence = re.search(r"\b(is|are|inhibits|requires?|triggers|applies|increases)\b", ln) or re.search(r"\b(with|by|for|to|of|under|as|and)$", ln)
        if not buf and len(ln.split()) <= 7 and not ln.endswith(".") and not looks_sentence:
            out.append("# " + ln); continue
        buf = (buf + " " + ln).strip()
        if buf.endswith("."):
            out += [s for s in re.split(r"(?<=\.)\s+(?=[A-Z])", buf)]; buf = ""
    if buf: out.append(buf)
    return "\n".join(out)


def load_pdf(path):
    from pypdf import PdfReader
    lines = []
    for pg in PdfReader(path).pages:
        lines += (pg.extract_text() or "").splitlines()
    return _join_wrapped(lines)


def load_docx(path):
    from docx import Document
    out = []
    for p in Document(path).paragraphs:
        t = p.text.strip()
        if not t: continue
        out.append(("# " + t) if p.style.name.lower().startswith(("heading", "title")) else t)
    return "\n".join(out)


def load_fhir(path):
    """Simplified FHIR R4 subset: Bundle/MedicationKnowledge (synonym, relatedMedicationKnowledge
    contraindicated, indicationGuideline) and Condition (code.coding ICD-10)."""
    d = json.load(open(path))
    res = [e.get("resource", e) for e in d.get("entry", [])] if d.get("resourceType") == "Bundle" else [d]
    out = ["# FHIR " + Path(path).stem]
    for r in res:
        rt = r.get("resourceType")
        if rt == "MedicationKnowledge":
            name = (r.get("code") or {}).get("text") or (r.get("code", {}).get("coding", [{}])[0].get("display"))
            if not name: continue
            for s in r.get("synonym", []): out.append(f"{name} is also known as {s}.")
            for rel in r.get("relatedMedicationKnowledge", []):
                other = rel.get("reference", {}).get("display") if isinstance(rel.get("reference"), dict) else None
                if other and "contra" in (rel.get("type", {}).get("text", "")).lower():
                    out.append(f"{name} is contraindicated with {other}.")
            for ig in r.get("indicationGuideline", []):
                for ind in ig.get("indication", []):
                    t = ind.get("concept", {}).get("text") if isinstance(ind, dict) else None
                    if t: out.append(f"{name} is indicated for {t}.")
        elif rt == "Condition":
            c = (r.get("code") or {})
            code = next((x for x in c.get("coding", []) if "icd" in x.get("system", "").lower()), None)
            if c.get("text") and code: out.append(f"{c['text']} is coded as ICD-10 {code['code']}.")
    return "\n".join(out)


LOADERS = {".txt": lambda p: Path(p).read_text(), ".pdf": load_pdf, ".docx": load_docx, ".json": load_fhir}


def load_dir(corpus_dir):
    """Yield (doc_id, text) for every supported file."""
    for p in sorted(Path(corpus_dir).iterdir()):
        if p.suffix.lower() in LOADERS:
            yield p.stem.split("_")[0], LOADERS[p.suffix.lower()](str(p))


def download_blob_corpus(container=None):
    """Pull raw docs from Azure Blob Storage into a temp dir. UNTESTED against live Azure."""
    cs = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if not cs: return None
    from azure.storage.blob import BlobServiceClient
    cont = BlobServiceClient.from_connection_string(cs).get_container_client(container or os.getenv("HCRAG_BLOB_CONTAINER", "raw-docs"))
    d = tempfile.mkdtemp(prefix="hcrag_blob_")
    for b in cont.list_blobs():
        Path(d, Path(b.name).name).write_bytes(cont.download_blob(b.name).readall())
    return d
