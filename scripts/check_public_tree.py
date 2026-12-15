"""Inspect a Git commit before publishing. Never print a matching secret or file content."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES = {
    "personal path": rb"(?i)(?:[/\\](?:users|home|private[/\\]var[/\\]folders)[/\\]|[a-z]:[/\\]users[/\\])",
    "credential in URL": rb"(?i)https?://[^/\s]+:[^/\s]+@",
    "provider token": rb"(?:gh[pousr]_[A-Za-z0-9]{25,}|github[_]pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16})",
    "private key": rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----",
    "tenant ID": rb"(?i)SFCPART[0-9]{5,}",
}
EXCLUDE = {".venv", ".env", ".pytest_cache", "__pycache__", ".mypy_cache", ".ruff_cache", ".DS_Store"}


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def check(ref: str) -> None:
    oid = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip().decode()
    files = git("ls-tree", "-r", "-z", oid).split(b"\0")
    issues = []

    def scan(raw: bytes, name: str) -> None:
        for label, regex in RULES.items():
            if re.search(regex, raw):
                issues.append(f"{name}: {label}")

    scan(git("cat-file", "commit", oid), "commit")
    for entry in files:
        if not entry:
            continue
        info, filename = entry.split(b"\t", 1)
        mode, kind, blob = info.split()
        path = Path(filename.decode())
        if kind != b"blob" or mode not in (b"100644", b"100755") or EXCLUDE.intersection(path.parts):
            issues.append(f"{path}: unexpected file type or local-only path")
            continue
        if path.name.startswith(".env.") and path.name != ".env.example":
            issues.append(f"{path}: environment configuration")
        scan(filename, "filename")
        scan(git("cat-file", "blob", blob.decode()), str(path))

    if issues:
        raise SystemExit("Publication blocked\n" + "\n".join(issues))
    print(f"Public-tree checks passed for {oid} ({len(files)-1} tracked files).")


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "HEAD")
