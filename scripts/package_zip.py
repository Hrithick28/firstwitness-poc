"""Package FirstWitness-PoC into a clean submission ZIP at V:\Road Safety\FirstWitness-PoC.zip."""

import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
OUT_ZIP = ROOT.parent / "FirstWitness-PoC.zip"

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".git", "venv", ".venv"}


def build_zip():
    with zipfile.ZipFile(OUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ROOT.rglob("*")):
            if any(part in EXCLUDE_DIRS for part in path.parts):
                continue
            if path.is_dir():
                continue
            # Keep uploads clean and omit runtime SQLite database files from repo ZIP
            if "uploads" in path.parts and path.name != ".gitkeep":
                continue
            if path.name.startswith("firstwitness_poc.db"):
                continue
            arcname = Path("FirstWitness-PoC") / path.relative_to(ROOT)
            zf.write(path, arcname)
    size_kb = round(OUT_ZIP.stat().st_size / 1024.0, 1)
    print(f"Created {OUT_ZIP} ({size_kb} KB)")


if __name__ == "__main__":
    build_zip()
