"""Prints first/last timestamp, gaps and rows per data source; writes data/cache/coverage.json.
Usage (from the repo root): .venv\\Scripts\\python.exe scripts\\check_data_coverage.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
from dg import config as C, data  # noqa: E402

cov = data.coverage()
lfs = [p.name for p in (C.ROOT / "data" / "delta_trades").glob("*.zip") if data.is_lfs_pointer(p)]
cov["lfs_pointer_files"] = lfs
for k, v in cov.items():
    print(f"{k:40s} {v}")
if lfs:
    print(f"\n{len(lfs)} raw Trade Data files are Git LFS pointers. Run: git lfs pull")
C.CACHE.mkdir(parents=True, exist_ok=True)
(C.CACHE / "coverage.json").write_text(json.dumps(cov, indent=2, default=str), encoding="utf-8")
print("\nwrote", C.CACHE / "coverage.json")
