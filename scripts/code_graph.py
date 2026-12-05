"""Token-optimization #3: AST structural map (Graphify-style). Emits docs/code_graph.json
(module -> imports, classes, functions, signatures) so agents read the map, not whole files."""
import ast, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hcrag.tokens import count
root = Path(__file__).resolve().parents[1]
g, full, mp = {}, 0, 0
for f in sorted((root / "src/hcrag").rglob("*.py")):
    src = f.read_text(); t = ast.parse(src); mod = ".".join(f.relative_to(root / "src").with_suffix("").parts)
    imps = sorted({(n.module or "") if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(t) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in (n.names if isinstance(n, ast.Import) else [None])})
    fns = [f"{n.name}({', '.join(a.arg for a in n.args.args)})" for n in t.body if isinstance(n, ast.FunctionDef)]
    cls = {c.name: [m.name for m in c.body if isinstance(m, ast.FunctionDef)] for c in t.body if isinstance(c, ast.ClassDef)}
    g[mod] = dict(imports=[i for i in imps if i.startswith("hcrag") or i.startswith(".")], functions=fns, classes=cls, doc=(ast.get_docstring(t) or "")[:120])
    full += count(src)
out = json.dumps(g, indent=1); mp = count(out)
(root / "docs/code_graph.json").write_text(out)
print(f"files={len(g)} full_source_tokens={full} map_tokens={mp} reduction={100*(1-mp/full):.1f}%")
