"""Runs the whole analysis on a directory on disk: walk -> parse -> resolve -> graph -> rules.

This module knows nothing about the database or HTTP, which makes it easy to test
against the fixture repos in tests/fixtures.
"""

import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx

from app.analysis.graph import build_graph
from app.analysis.model import ParsedFile
from app.analysis.python_parser import parse_python
from app.analysis.resolve import resolve_all
from app.analysis.rules import Finding, run_rules
from app.analysis.ts_parser import parse_typescript

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".next",
    "coverage", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "site-packages",
    ".turbo", ".cache", "out", ".idea", ".vscode", "vendor",
}  # fmt: skip
LANGUAGES = {
    ".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "typescript",
    ".jsx": "typescript", ".mjs": "typescript", ".cjs": "typescript", ".mts": "typescript",
}  # fmt: skip
MAX_FILE_BYTES = 1_000_000

Progress = Callable[[int, str], None]


@dataclass
class AnalysisResult:
    graph: nx.MultiDiGraph
    findings: list[Finding]
    sources: dict[str, str]  # path -> file text, for the code viewer and the AI
    summary: dict = field(default_factory=dict)


def walk_repo(root: Path) -> tuple[dict[str, str], dict[str, str], list[dict]]:
    """Returns (code files path->language, tsconfig path->text, skipped files)."""
    code: dict[str, str] = {}
    tsconfigs: dict[str, str] = {}
    skipped: list[dict] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if os.path.islink(full):
                continue
            if name.startswith("tsconfig") and name.endswith(".json"):
                tsconfigs[rel] = Path(full).read_text("utf-8", errors="replace")
                continue
            ext = os.path.splitext(name)[1]
            if ext not in LANGUAGES or name.endswith((".d.ts", ".min.js")):
                continue
            if os.path.getsize(full) > MAX_FILE_BYTES:
                skipped.append({"path": rel, "reason": "file larger than 1 MB"})
                continue
            code[rel] = LANGUAGES[ext]
    return code, tsconfigs, skipped


def analyze_directory(
    root: Path, repo_name: str, progress: Progress | None = None
) -> AnalysisResult:
    report = progress or (lambda pct, msg: None)

    report(20, "Finding source files")
    code, tsconfigs, skipped = walk_repo(root)

    report(30, f"Parsing {len(code)} files")
    parsed: dict[str, ParsedFile] = {}
    sources: dict[str, str] = {}
    for i, (rel, language) in enumerate(code.items()):
        text = (root / rel).read_text("utf-8", errors="replace")
        sources[rel] = text
        try:
            pf = parse_python(rel, text) if language == "python" else parse_typescript(rel, text)
        except Exception as exc:  # a parser bug must not kill the whole analysis
            pf = ParsedFile(path=rel, language=language, errors=[f"parser crashed: {exc!r}"])
        parsed[rel] = pf
        if i % 200 == 0 and code:
            report(30 + int(30 * i / len(code)), f"Parsed {i}/{len(code)} files")

    report(60, "Resolving imports")
    resolve_all(parsed, tsconfigs)

    report(70, "Building graph")
    graph = build_graph(parsed, repo_name)

    report(85, "Checking structure rules")
    findings = run_rules(graph)

    node_types = Counter(d["type"] for _, d in graph.nodes(data=True))
    edge_types = Counter(d["type"] for _, _, d in graph.edges(data=True))
    unresolved_imports = sum(
        1
        for _, v, d in graph.edges(data=True)
        if d["type"] == "imports" and v.startswith("unresolved:")
    )
    unmatched_http = sum(
        1
        for _, d in graph.nodes(data=True)
        for c in d["meta"].get("http_calls", [])
        if c.get("unmatched")
    )
    summary = {
        "files": len(parsed),
        "languages": dict(Counter(code.values())),
        "node_types": dict(node_types),
        "edge_types": dict(edge_types),
        "findings": len(findings),
        "unresolved_imports": unresolved_imports,
        "unmatched_http_calls": unmatched_http,
        "parse_errors": sum(1 for pf in parsed.values() if pf.errors),
        "skipped_files": skipped,
    }
    return AnalysisResult(graph=graph, findings=findings, sources=sources, summary=summary)
