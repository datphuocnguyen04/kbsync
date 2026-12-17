"""Fail the build if anything that looks like a credential is in the source tree."""
import re
import sys
from pathlib import Path

PATTERNS = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "AWS access key": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "Private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "Filled-in API key": re.compile(r"^(GEMINI_)?API_KEY=(?!your-|$)\S{20,}", re.MULTILINE),
}
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}

hits = []
for path in Path(".").rglob("*"):
    if not path.is_file() or SKIP_DIRS & set(path.parts) or path.name == ".env":
        continue
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    for name, pattern in PATTERNS.items():
        if pattern.search(text):
            hits.append(f"{path}: {name}")
print("\n".join(hits) or "secret scan: clean")
sys.exit(1 if hits else 0)
