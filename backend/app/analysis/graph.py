"""Builds the single typed graph that both views (and the rules) query.

Node ids:   folder:<path>  file:<path>  sym:<path>#<name>  table:<name>  unresolved:<spec>
Node types: folder, file, component, hook, api_client, route, schema, service, orm_model,
            table, unresolved
Edge types: contains, imports, renders, calls, http_request, uses_schema, reads_table,
            writes_table, references (table -> table it has a foreign key to).
            Every edge has confidence "confirmed" or "inferred".
"""

import posixpath
import re
from dataclasses import dataclass

import networkx as nx

from app.analysis.model import ParsedFile, Symbol
from app.analysis.resolve import follow_barrel

GRAPH_KINDS = {"component", "page", "hook", "api_client", "route", "schema", "service", "orm_model"}
API_BASE_HINT = re.compile(r"(base|url|host|api|origin|server|endpoint)", re.I)


def file_id(path: str) -> str:
    return f"file:{path}"


def folder_id(path: str) -> str:
    return f"folder:{path or '.'}"


def sym_id(path: str, name: str) -> str:
    return f"sym:{path}#{name}"


@dataclass(frozen=True)
class Target:
    kind: str  # "symbol" or "module"
    path: str
    name: str = ""


class GraphBuilder:
    def __init__(self, parsed: dict[str, ParsedFile], repo_name: str) -> None:
        self.parsed = parsed
        self.repo_name = repo_name
        self.g = nx.MultiDiGraph()
        self.scopes: dict[str, dict[str, Target]] = {}

    # ------------------------------------------------------------------ helpers
    def add_node(self, node_id: str, type_: str, role: str, label: str, **attrs) -> None:
        if node_id not in self.g:
            self.g.add_node(node_id, type=type_, role=role, label=label, meta={}, **attrs)

    def add_edge(self, src: str, dst: str, type_: str, confidence: str = "confirmed", **meta):
        if self.g.has_edge(src, dst, key=type_):
            data = self.g.edges[src, dst, type_]
            if confidence == "confirmed":
                data["confidence"] = "confirmed"
            return
        self.g.add_edge(src, dst, key=type_, type=type_, confidence=confidence, meta=meta)

    # ------------------------------------------------------------------ build
    def build(self) -> nx.MultiDiGraph:
        self._classify_classes()
        self._folders_and_files()
        self._symbols()
        self._build_scopes()
        self._imports()
        self._route_paths()
        self._table_columns()
        self._symbol_edges()
        self._http_edges()
        return self.g

    def _classify_classes(self) -> None:
        """Upgrade plain classes whose base class is a schema/ORM model (by name)."""
        orm_bases = set()
        for pf in self.parsed.values():
            orm_bases |= set(pf.meta.get("orm_bases", []))
            orm_bases |= {s.name for s in pf.symbols if s.kind == "orm_base"}
        changed = True
        while changed:
            changed = False
            schemas = {
                s.name for pf in self.parsed.values() for s in pf.symbols if s.kind == "schema"
            }
            models = {
                s.name for pf in self.parsed.values() for s in pf.symbols if s.kind == "orm_model"
            }
            for pf in self.parsed.values():
                for s in pf.symbols:
                    if s.kind != "class":
                        continue
                    bases = set(s.meta.get("bases", []))
                    if bases & (orm_bases | models):
                        s.kind, changed = "orm_model", True
                        s.meta["inferred_from_base"] = True
                    elif bases & schemas:
                        s.kind, changed = "schema", True
                        s.meta["inferred_from_base"] = True
        for pf in self.parsed.values():
            if pf.language == "python" and pf.role in {"module", "util"}:
                kinds = {s.kind for s in pf.symbols}
                if "orm_model" in kinds:
                    pf.role = "models"
                elif "schema" in kinds:
                    pf.role = "schemas"

    def _folders_and_files(self) -> None:
        self.add_node(folder_id(""), "folder", "folder", self.repo_name, path="")
        for path, pf in self.parsed.items():
            parent = posixpath.dirname(path)
            child = file_id(path)
            self.add_node(
                child,
                "file",
                pf.role,
                posixpath.basename(path),
                path=path,
                language=pf.language,
            )
            self.g.nodes[child]["meta"].update(
                errors=pf.errors,
                external_imports=sorted({r.spec for r in pf.imports if r.external}),
            )
            while True:
                fid = folder_id(parent)
                self.add_node(
                    fid,
                    "folder",
                    "folder",
                    posixpath.basename(parent) or self.repo_name,
                    path=parent,
                )
                self.add_edge(fid, child, "contains")
                if not parent:
                    break
                child, parent = fid, posixpath.dirname(parent)

    def _symbols(self) -> None:
        for path, pf in self.parsed.items():
            for s in pf.symbols:
                if s.kind not in GRAPH_KINDS:
                    continue
                type_ = "component" if s.kind == "page" else s.kind
                nid = sym_id(path, s.name)
                self.add_node(
                    nid, type_, s.kind, s.name, path=path, line=s.line, end_line=s.end_line
                )
                meta = self.g.nodes[nid]["meta"]
                if s.http_calls:
                    meta["http_calls"] = [vars(h) for h in s.http_calls]
                if s.kind == "route":
                    meta.update(methods=s.meta["methods"], local_path=s.meta["local_path"])
                    meta["session_params"] = s.meta.get("session_params", [])
                    meta["session_call_lines"] = s.meta.get("session_call_lines", [])
                if s.kind in {"route", "service"}:
                    meta["db_ops"] = [vars(d) for d in s.db_ops]
                if s.kind == "orm_model":
                    table = s.meta.get("tablename") or s.name.lower()
                    meta["table"] = table
                    tid = f"table:{table}"
                    self.add_node(tid, "table", "table", table)
                    self.g.nodes[tid]["meta"].setdefault("models", []).append(nid)
                self.add_edge(file_id(path), nid, "contains")

    # ------------------------------------------------------------------ scopes
    def _target_for(self, path: str, name: str) -> Target:
        found = follow_barrel(self.parsed, path, name)
        if found:
            return Target("symbol", found[0], found[1])
        return Target("symbol", path, name)

    def _build_scopes(self) -> None:
        for path, pf in self.parsed.items():
            scope: dict[str, Target] = {}
            for ref in pf.imports:
                if ref.is_reexport:
                    continue
                for local, name in ref.bindings.items():
                    if local in ref.submodules:
                        scope[local] = Target("module", ref.submodules[local])
                    elif not ref.resolved:
                        continue
                    elif ref.namespace or name == "*":
                        scope[local] = Target("module", ref.resolved)
                    else:
                        scope[local] = self._target_for(ref.resolved, name)
            for s in pf.symbols:
                scope[s.name] = Target("symbol", path, s.name)
            self.scopes[path] = scope

    def resolve_name(self, path: str, dotted: str) -> Target | None:
        scope = self.scopes.get(path, {})
        head, _, tail = dotted.partition(".")
        target = scope.get(head)
        if target is None:
            return None
        if target.kind == "module":
            if not tail:
                return target
            return self._target_for(target.path, tail.split(".")[0])
        if tail:  # `UsersService.readUsers`: the method, when it is a symbol of its own
            member = f"{target.name}.{tail.split('.')[0]}"
            pf = self.parsed.get(target.path)
            if pf is not None and pf.symbol(member) is not None:
                return Target("symbol", target.path, member)
        return target

    def node_for(self, target: Target | None) -> str | None:
        if target is None or target.kind != "symbol":
            return None
        nid = sym_id(target.path, target.name)
        return nid if nid in self.g else None

    # ------------------------------------------------------------------ edges
    def _imports(self) -> None:
        for path, pf in self.parsed.items():
            src = file_id(path)
            for ref in pf.imports:
                meta = {
                    "line": ref.line,
                    "spec": ref.spec,
                    "type_only": ref.type_only,
                    "lazy": ref.lazy,
                }
                targets: set[str] = set(ref.submodules.values())
                if ref.resolved:
                    targets.add(ref.resolved)
                    # TS barrel: also link straight to the file that defines each name
                    if pf.language == "typescript":
                        for name in ref.bindings.values():
                            if name == "*":
                                continue
                            real = follow_barrel(self.parsed, ref.resolved, name)
                            if real and real[0] != ref.resolved:
                                targets.add(real[0])
                                targets.discard(ref.resolved)
                if targets:
                    for t in targets:
                        if t == path:
                            continue
                        self._import_edge(src, file_id(t), ref.confidence, meta)
                elif not ref.external:
                    uid = f"unresolved:{ref.spec}"
                    self.add_node(uid, "unresolved", "unresolved", ref.spec)
                    self.add_edge(src, uid, "imports", "inferred", **meta)

    def _import_edge(self, src: str, dst: str, confidence: str, meta: dict) -> None:
        if self.g.has_edge(src, dst, key="imports"):
            data = self.g.edges[src, dst, "imports"]["meta"]
            # the edge is only "type-only"/"lazy" if every import between the files is
            data["type_only"] = data["type_only"] and meta["type_only"]
            data["lazy"] = data["lazy"] and meta["lazy"]
            return
        self.add_edge(src, dst, "imports", confidence, **dict(meta))

    def _route_paths(self) -> None:
        """Compute full route paths by following include_router(..., prefix=...)."""
        parents: dict[tuple[str, str], tuple[tuple[str, str], str]] = {}
        for path, pf in self.parsed.items():
            for inc in pf.meta.get("includes", []):
                if not inc["parent"] or not inc["target"]:
                    continue
                target = self.resolve_name(path, inc["target"])
                if target is None and inc["target"] in pf.meta.get("routers", {}):
                    target = Target("symbol", path, inc["target"])
                if target is None or target.kind != "symbol":
                    continue
                parents.setdefault(
                    (target.path, target.name), ((path, inc["parent"]), inc["prefix"])
                )

        def full_prefix(key: tuple[str, str], seen: frozenset) -> tuple[str, bool]:
            router = (
                self.parsed[key[0]].meta.get("routers", {}).get(key[1], {})
                if key[0] in self.parsed
                else {}
            )
            own = router.get("prefix", "")
            if router.get("is_app"):
                return own, True
            if key in parents and key not in seen:
                parent_key, inc_prefix = parents[key]
                prefix, mounted = full_prefix(parent_key, seen | {key})
                return prefix + inc_prefix + own, mounted
            return own, False

        # `{API_V1_STR}` placeholders whose constant has exactly one value in the repo
        values: dict[str, set[str]] = {}
        for pf in self.parsed.values():
            for name, value in pf.meta.get("path_constants", {}).items():
                values.setdefault(name, set()).add(value)
        known = {name: vals.pop() for name, vals in values.items() if len(vals) == 1}

        def fill(prefix: str) -> str:
            return re.sub(r"\{(\w+)\}", lambda m: known.get(m.group(1), m.group(0)), prefix)

        for path, pf in self.parsed.items():
            for s in pf.symbols:
                if s.kind != "route":
                    continue
                prefix, mounted = full_prefix((path, s.meta["router"]), frozenset())
                full = re.sub(r"/+", "/", fill(prefix) + s.meta["local_path"]) or "/"
                if len(full) > 1:
                    full = full.rstrip("/")
                meta = self.g.nodes[sym_id(path, s.name)]["meta"]
                meta.update(path=full, mounted=mounted)
                self.g.nodes[sym_id(path, s.name)]["label"] = (
                    f"{' '.join(s.meta['methods'])} {full}"
                )

    # ------------------------------------------------------------------ tables
    def _model_fields(self, path: str, name: str, seen: frozenset = frozenset()) -> list[dict]:
        """A class's fields, its base classes' first (SQLModel tables inherit most columns)."""
        pf = self.parsed.get(path)
        s = pf.symbol(name) if pf is not None else None
        if s is None or (path, name) in seen:
            return []
        merged: dict[str, dict] = {}
        for base in s.meta.get("bases", []):
            target = self.resolve_name(path, base)
            if target is not None and target.kind == "symbol":
                for f in self._model_fields(target.path, target.name, seen | {(path, name)}):
                    merged[f["name"]] = f
        for f in s.meta.get("fields", []):
            merged[f["name"]] = f
        return list(merged.values())

    def _table_columns(self) -> None:
        """Columns and relationships on each table, and `references` edges between tables."""
        table_of_model: dict[str, str] = {}  # model class name -> table node id
        for nid, data in list(self.g.nodes(data=True)):
            if data["type"] != "orm_model":
                continue
            fields = self._model_fields(data["path"], data["label"])
            columns = [f for f in fields if not f.get("relationship")]
            relationships = [f for f in fields if f.get("relationship")]
            data["meta"].update(columns=columns, relationships=relationships)
            table = f"table:{data['meta']['table']}"
            table_of_model.setdefault(data["label"], table)
            tmeta = self.g.nodes[table]["meta"]
            if not tmeta.get("columns"):
                tmeta.update(columns=columns, relationships=relationships, model=nid)

        tables = [(t, d["meta"]) for t, d in self.g.nodes(data=True) if d["type"] == "table"]
        for table, meta in tables:
            for col in meta.get("columns", []):
                target = f"table:{col['fk'].split('.')[0]}" if col.get("fk") else None
                if target is not None and target in self.g and target != table:
                    self._reference(table, target, "confirmed", f"{col['name']} → {col['fk']}")
        # A relationship with no foreign key we could see still links the two tables.
        for table, meta in tables:
            for rel in meta.get("relationships", []):
                other = table_of_model.get(rel.get("target") or "")
                if not other or other == table:
                    continue
                if self.g.has_edge(table, other, "references") or self.g.has_edge(
                    other, table, "references"
                ):
                    continue
                # The "many" side is referenced by the other side (User.items -> item.owner_id).
                src, dst = (other, table) if rel.get("many") else (table, other)
                self._reference(src, dst, "inferred", f"relationship {rel['name']}")

    def _reference(self, src: str, dst: str, confidence: str, via: str) -> None:
        if self.g.has_edge(src, dst, "references"):
            self.g.edges[src, dst, "references"]["meta"]["via"].append(via)
        else:
            self.add_edge(src, dst, "references", confidence, via=[via])

    def _symbol_edges(self) -> None:
        models_by_name: dict[str, list[str]] = {}
        for nid, data in self.g.nodes(data=True):
            if data["type"] == "orm_model":
                models_by_name.setdefault(data["label"], []).append(nid)

        for path, pf in self.parsed.items():
            module_level = pf.meta.get("module_level")
            if module_level:
                pseudo = Symbol(
                    "<module>",
                    "module",
                    0,
                    0,
                    calls=module_level["calls"],
                    renders=module_level["renders"],
                )
                self._edges_from(path, file_id(path), pseudo, models_by_name)
            for s in pf.symbols:
                nid = sym_id(path, s.name)
                if nid in self.g:
                    self._edges_from(path, nid, s, models_by_name)

    def _edges_from(self, path: str, src: str, s: Symbol, models_by_name: dict) -> None:
        for tag in s.renders:
            dst = self.node_for(self.resolve_name(path, tag))
            if dst and dst != src and self.g.nodes[dst]["type"] == "component":
                self.add_edge(src, dst, "renders")
        for call in s.calls:
            dst = self.node_for(self.resolve_name(path, call))
            if not dst or dst == src:
                continue
            if self.g.nodes[dst]["type"] in {"hook", "api_client", "service"}:
                self.add_edge(src, dst, "calls")
        for ref in s.meta.get("schema_refs", []):
            dst = self.node_for(self.resolve_name(path, ref))
            if dst and self.g.nodes[dst]["type"] == "schema":
                self.add_edge(src, dst, "uses_schema")
        for op in s.db_ops:
            dst = self.node_for(self.resolve_name(path, op.model))
            confidence = "inferred"  # ORM usage is recognised by naming patterns
            if dst is None and len(models_by_name.get(op.model, [])) == 1:
                dst = models_by_name[op.model][0]
            if dst is None or self.g.nodes[dst]["type"] != "orm_model":
                continue
            table = f"table:{self.g.nodes[dst]['meta']['table']}"
            edge = "reads_table" if op.op == "read" else "writes_table"
            self.add_edge(src, table, edge, confidence, model=dst, line=op.line)

    # ------------------------------------------------------------------ HTTP
    def _http_edges(self) -> None:
        routes = [
            (nid, data)
            for nid, data in self.g.nodes(data=True)
            if data["type"] == "route" and "path" in data["meta"]
        ]
        route_segs = [(nid, data, split_path(data["meta"]["path"])) for nid, data in routes]
        for nid, data in list(self.g.nodes(data=True)):
            for call in data["meta"].get("http_calls", []):
                url = normalize_url(call["url"])
                match = None
                if url is not None:
                    match = best_route_match(url, call["method"], route_segs)
                if match:
                    route_id, confidence = match
                    self.add_edge(
                        nid,
                        route_id,
                        "http_request",
                        confidence,
                        url=call["url"],
                        method=call["method"],
                        line=call["line"],
                    )
                else:
                    call["unmatched"] = True


def normalize_url(url: str | None) -> str | None:
    if not url:
        return None
    url = url.split("?")[0].split("#")[0]
    if "://" in url:
        rest = url.split("://", 1)[1]
        url = "/" + rest.split("/", 1)[1] if "/" in rest else "/"
    # drop a leading `{API_BASE_URL}` style piece
    m = re.match(r"^\{([^}]*)\}", url)
    if m and API_BASE_HINT.search(m.group(1)):
        url = url[m.end() :]
    if not url.startswith("/"):
        return None
    return url.rstrip("/") or "/"


def split_path(path: str) -> list[str]:
    return [seg for seg in path.split("/") if seg]


def _seg_match(front: str, back: str) -> tuple[bool, bool]:
    """(matches, literal) for one segment."""
    f_param = front.startswith("{") or front.startswith(":")
    b_param = back.startswith("{")
    if f_param or b_param:
        return True, False
    return front == back, True


def best_route_match(url: str, method: str, routes) -> tuple[str, str] | None:
    front = split_path(url)
    best: tuple[int, str, str] | None = None
    for nid, data, back in routes:
        methods = data["meta"]["methods"]
        if method and method.upper() not in methods and "API_ROUTE" not in methods:
            continue
        # Try aligning the ends of both paths. Extra leading segments on either side are
        # allowed (frontend: "/api" proxy prefix; backend: an axios baseURL we can't see),
        # but such matches are only "inferred".
        for f_skip, b_skip in (
            [(0, 0)]
            + [(s, 0) for s in range(1, len(front))]
            + [(0, s) for s in range(1, len(back))]
        ):
            candidate, target = front[f_skip:], back[b_skip:]
            if len(candidate) != len(target) or not target:
                continue
            results = [_seg_match(f, b) for f, b in zip(candidate, target, strict=True)]
            if not all(ok for ok, _ in results):
                continue
            literals = sum(1 for _, lit in results if lit)
            if literals == 0:
                continue  # "/{id}" alone matches everything; not useful evidence
            # exact: nothing skipped, and every fixed backend segment met the same fixed text
            exact = (
                f_skip == 0
                and b_skip == 0
                and all(
                    lit
                    for (_, lit), b in zip(results, target, strict=True)
                    if not b.startswith("{")
                )
            )
            confidence = "confirmed" if exact else "inferred"
            # On a tie, prefer the exact match: "/users/{id}" is "/users/{user_id}", not "/users/me"
            score = literals * 10 - f_skip - b_skip + (5 if exact else 0)
            if best is None or score > best[0]:
                best = (score, nid, confidence)
            break
    return (best[1], best[2]) if best else None


def build_graph(parsed: dict[str, ParsedFile], repo_name: str) -> nx.MultiDiGraph:
    return GraphBuilder(parsed, repo_name).build()


def import_cycles(g: nx.MultiDiGraph) -> list[list[str]]:
    """Runtime import cycles between files (ignores type-only and function-level imports)."""
    sub = nx.DiGraph()
    for u, v, data in g.edges(data=True):
        if data["type"] != "imports" or not v.startswith("file:"):
            continue
        if data["meta"].get("type_only") or data["meta"].get("lazy"):
            continue
        sub.add_edge(u, v)
    cycles = []
    for scc in nx.strongly_connected_components(sub):
        if len(scc) < 2:
            continue
        cycle = nx.find_cycle(sub.subgraph(scc))
        cycles.append([u for u, _ in cycle])
    cycles.sort(key=lambda c: (len(c), c))
    return cycles
