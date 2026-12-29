"""复测固定样例的 OWL 结构与逻辑判定。"""
import sys
from pathlib import Path
from scan import scan

cases = Path(sys.argv[1])
for spec in (cases / "expected.txt").read_text().split():
    source, expected = spec.split("=")
    file = cases / Path(source).name
    result = scan("themis", file.read_bytes(), "--hermit")
    print(file.name, result, flush=True)
    if result["status"] != expected or (expected == "ok" and result["requiresTask"] != (file.name == "revised.owl")):
        raise ValueError(file.name)
