"""Deterministic structure rules. Each rule is a function: graph -> list[Finding].

Rules *find* problems. The LLM only explains them later (Milestone 11).

Design decision (Milestone 10 open question): the "feature spread" rule detects the
repo's own convention instead of enforcing one ideal layout. It measures how many
layer folders a typical feature spans in *this* repo and only flags features that are
spread much wider than that. The other rules are universal smells.
"""

import posixpath
import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field

import networkx as nx

from app.analysis.graph import import_cycles

ROOT_DIRS = {"src", "app", "frontend", "backend", "client", "server", "web", "api_app", "packages"}
LAYER_DIRS = {
    "components", "component", "pages", "page", "routes", "route", "routers", "views", "screens",
    "hooks", "api", "apis", "services", "service", "crud", "models", "model", "schemas", "schema",
    "features", "modules", "store", "stores", "slices", "utils", "lib", "helpers", "types",
    "controllers", "endpoints", "repositories", "containers", "ui", "core", "v1", "v2",
}  # fmt: skip
GENERIC_NAMES = {
    "index", "main", "app", "types", "type", "utils", "util", "helpers", "helper", "constants",
    "config", "settings", "base", "common", "shared", "core", "deps", "db", "database",
    "session", "init", "__init__", "api", "client", "router", "routes", "models", "schemas",
    "crud", "services", "hooks", "components", "lib", "layout", "root", "test", "tests",
    "conftest", "security", "global", "globals", "styles", "theme", "error", "errors",
}  # fmt: skip
NAME_NOISE = {
    "page", "view", "screen", "service", "api", "route", "routes", "router", "hook", "use",
    "crud", "model", "schema", "component", "store", "slice", "controller", "list", "form",
    "card", "item", "detail", "details", "table", "modal", "dialog", "query", "queries",
    "mutation", "test", "spec", "create", "update", "delete", "edit", "add", "get",
}  # fmt: skip
UTIL_DIRS = {"utils", "util", "helpers", "lib", "common", "shared"}


@dataclass
class Finding:
    rule_id: str
    severity: str  # "info", "warning", "error"
    title: str
    message: str
    node_ids: list[str]
    meta: dict = field(default_factory=dict)


def _words(name: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [w.lower() for w in re.split(r"[\s_\-.]+", spaced) if w]


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def feature_of(path: str) -> tuple[str | None, str | None]:
    """Guess (feature, layer folder) for a file path. Heuristic, see module docstring.

    frontend/src/components/users/UserCard.tsx -> ("user", "components")
    frontend/src/hooks/useUsers.ts             -> ("user", "hooks")
    backend/app/api/routes/items.py            -> ("item", "routes")
    """
    parts = path.split("/")
    dirs, filename = parts[:-1], parts[-1]
    stem = filename.split(".")[0]
    layer = None
    for d in dirs:
        low = d.lower()
        if low in ROOT_DIRS:
            continue
        if low in LAYER_DIRS:
            layer = low
            continue
        if low not in GENERIC_NAMES:
            words = [w for w in _words(d) if w not in NAME_NOISE]
            if words:
                return _singular(words[0]), layer or "(feature folder)"
    if stem.lower() in GENERIC_NAMES:
        return None, layer
    words = [w for w in _words(stem) if w not in NAME_NOISE and w not in GENERIC_NAMES]
    if not words:
        return None, layer
    return _singular(words[0]), layer


def _is_test(g: nx.MultiDiGraph, file_node: str) -> bool:
    return g.nodes[file_node].get("role") == "test"


# ------------------------------------------------------------------ rules


def rule_component_direct_fetch(g: nx.MultiDiGraph) -> list[Finding]:
    out = []
    for nid, data in g.nodes(data=True):
        if data["type"] != "component":
            continue
        direct = [c for c in data["meta"].get("http_calls", []) if c["via"] in {"fetch", "axios"}]
        if not direct:
            continue
        calls = ", ".join(f"{c['method']} {c['url'] or '?'} (line {c['line']})" for c in direct)
        out.append(
            Finding(
                rule_id="component-direct-fetch",
                severity="warning",
                title=f"{data['label']} calls the API directly",
                message=(
                    f"Component `{data['label']}` makes HTTP requests itself: {calls}. Moving "
                    "requests into an API module or a data hook keeps components focused on "
                    "rendering and lets other components reuse the call."
                ),
                node_ids=[nid],
                meta={"calls": direct},
            )
        )
    return out


def rule_route_direct_db(g: nx.MultiDiGraph) -> list[Finding]:
    out = []
    for nid, data in g.nodes(data=True):
        if data["type"] != "route":
            continue
        lines = data["meta"].get("session_call_lines", [])
        if not lines:
            continue
        tables = sorted(
            {
                g.nodes[v]["label"]
                for _, v, d in g.out_edges(nid, data=True)
                if d["type"] in {"reads_table", "writes_table"}
            }
        )
        out.append(
            Finding(
                rule_id="route-direct-db",
                severity="warning",
                title=f"Route {data['label']} uses the database session directly",
                message=(
                    f"The handler `{nid.split('#')[-1]}` calls the DB session itself "
                    f"(lines {', '.join(map(str, sorted(set(lines))))})"
                    + (f", touching {', '.join(tables)}" if tables else "")
                    + ". Putting queries in a service/CRUD layer keeps HTTP concerns separate from "
                    "data access and makes the logic testable without a request."
                ),
                node_ids=[nid] + [f"table:{t}" for t in tables],
                meta={"session_call_lines": lines},
            )
        )
    return out


def rule_single_feature_util(g: nx.MultiDiGraph) -> list[Finding]:
    out = []
    for nid, data in g.nodes(data=True):
        if data["type"] != "file" or _is_test(g, nid):
            continue
        path = data["path"]
        dirs = {d.lower() for d in path.split("/")[:-1]}
        stem = posixpath.basename(path).split(".")[0].lower()
        if not (dirs & UTIL_DIRS or stem in {"utils", "helpers"}):
            continue
        importers = sorted(
            {
                u
                for u, _, d in g.in_edges(nid, data=True)
                if d["type"] == "imports" and u.startswith("file:") and not _is_test(g, u)
            }
        )
        if not importers:
            continue
        features = {feature_of(g.nodes[u]["path"])[0] for u in importers}
        features.discard(None)
        if len(importers) == 1 or (len(features) == 1 and len(importers) <= 5):
            who = g.nodes[importers[0]]["path"] if len(importers) == 1 else next(iter(features))
            out.append(
                Finding(
                    rule_id="single-feature-util",
                    severity="info",
                    title=f"{data['label']} is shared code used by only one feature",
                    message=(
                        f"`{path}` lives in a shared folder but is only imported by "
                        + (f"`{who}`" if len(importers) == 1 else f"the '{who}' feature")
                        + f" ({len(importers)} importer(s)). Consider moving it next to the code "
                        "that uses it, so shared folders contain only genuinely shared code."
                    ),
                    node_ids=[nid] + importers,
                    meta={"importers": importers, "features": sorted(features)},
                )
            )
    return out


def rule_scattered_feature(g: nx.MultiDiGraph, min_layers: int = 4) -> list[Finding]:
    by_lang: dict[str, dict[str, dict[str, list[str]]]] = {}
    for nid, data in g.nodes(data=True):
        if data["type"] != "file" or _is_test(g, nid):
            continue
        feature, layer = feature_of(data["path"])
        if not feature or not layer:
            continue
        lang = data.get("language", "?")
        by_lang.setdefault(lang, {}).setdefault(feature, {}).setdefault(layer, []).append(nid)

    out = []
    for lang, features in by_lang.items():
        spreads = [len(layers) for layers in features.values()]
        if len(spreads) < 3:
            continue
        typical = statistics.median(spreads)
        for feature, layers in features.items():
            n = len(layers)
            if n >= min_layers and n >= typical + 2:
                files = [f for fs in layers.values() for f in fs]
                out.append(
                    Finding(
                        rule_id="scattered-feature",
                        severity="info",
                        title=f"Feature '{feature}' is spread across {n} folders",
                        message=(
                            f"Files for '{feature}' ({lang}) live in {n} different folders: "
                            f"{', '.join(sorted(layers))}. A typical feature in this repo spans "
                            f"{typical:g}. Grouping a feature's files together (or following the "
                            "same layering as the rest of the repo) makes it easier to find and "
                            "change everything about that feature at once."
                        ),
                        node_ids=files,
                        meta={"layers": {k: v for k, v in layers.items()}, "typical": typical},
                    )
                )
    return out


def rule_circular_imports(g: nx.MultiDiGraph) -> list[Finding]:
    out = []
    for cycle in import_cycles(g):
        names = [g.nodes[n]["path"] for n in cycle]
        out.append(
            Finding(
                rule_id="circular-import",
                severity="warning",
                title=f"Circular import between {len(cycle)} files",
                message=(
                    "These files import each other in a loop: "
                    + " → ".join(names + [names[0]])
                    + ". Cycles make load order fragile (Python may hit partially initialised "
                    "modules) and mean none of these files can be understood or reused alone. "
                    "Usually one shared piece should move into its own module."
                ),
                node_ids=cycle,
            )
        )
    return out


RULES: list[Callable[[nx.MultiDiGraph], list[Finding]]] = [
    rule_circular_imports,
    rule_route_direct_db,
    rule_component_direct_fetch,
    rule_single_feature_util,
    rule_scattered_feature,
]


def run_rules(g: nx.MultiDiGraph) -> list[Finding]:
    findings: list[Finding] = []
    for rule in RULES:
        findings.extend(rule(g))
    order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (order[f.severity], f.rule_id, f.title))
    return findings
