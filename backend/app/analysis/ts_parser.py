"""Reads one TypeScript/JavaScript (incl. JSX/TSX) file with tree-sitter.

tree-sitter builds a syntax tree from text only; the analyzed code is never run.
"""

import re
from pathlib import PurePosixPath

import tree_sitter_typescript as tst
from tree_sitter import Language, Node, Parser

from app.analysis.model import HttpCall, ImportRef, ParsedFile, Symbol

TS_LANGUAGE = Language(tst.language_typescript())
TSX_LANGUAGE = Language(tst.language_tsx())
_ts_parser = Parser(TS_LANGUAGE)
_tsx_parser = Parser(TSX_LANGUAGE)

ASSET_EXTS = (
    ".css", ".scss", ".sass", ".less", ".svg", ".png", ".jpg", ".jpeg", ".gif",
    ".webp", ".ico", ".json", ".md", ".woff", ".woff2", ".ttf",
)  # fmt: skip
HOOK_RE = re.compile(r"^use[A-Z0-9]")
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request"}
CLIENT_NAME_RE = re.compile(r"(api|client|http|axios|instance|request)", re.I)
WRAPPERS = {"memo", "forwardRef", "React.memo", "React.forwardRef", "observer", "styled"}
PAGE_DIRS = {"pages", "routes", "views", "screens"}
JSX_TYPES = {"jsx_element", "jsx_self_closing_element", "jsx_fragment"}
FUNCTION_TYPES = {"arrow_function", "function_expression", "function", "generator_function"}


def text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text else ""


def string_value(node: Node | None) -> str | None:
    """Value of a string literal or template literal; ${expr} becomes {param}."""
    if node is None:
        return None
    if node.type == "string":
        return "".join(text(c) for c in node.children if c.type == "string_fragment")
    if node.type == "template_string":
        parts = []
        for child in node.children:
            if child.type == "string_fragment":
                parts.append(text(child))
            elif child.type == "template_substitution":
                inner = text(child)[2:-1].strip()
                parts.append("{" + (inner if re.fullmatch(r"[\w.]+", inner) else "param") + "}")
        return "".join(parts)
    if node.type == "binary_expression":  # BASE_URL + "/users"
        left = string_value(node.child_by_field_name("left"))
        right = string_value(node.child_by_field_name("right"))
        if left is not None or right is not None:
            return (left or "") + (right or "")
    if node.type in {"identifier", "member_expression"}:
        return "{" + text(node) + "}"
    return None


def callee_name(node: Node | None) -> str | None:
    if node is None:
        return None
    if node.type in {"await_expression", "non_null_expression"} and node.named_children:
        # tree-sitter reads `await api.get<T>(url)` as a call whose callee is `await api.get`
        return callee_name(node.named_children[0])
    if node.type == "identifier":
        return text(node)
    if node.type == "member_expression":
        obj = node.child_by_field_name("object")
        prop = node.child_by_field_name("property")
        if obj is not None and prop is not None and obj.type in {"identifier", "this"}:
            return f"{text(obj)}.{text(prop)}"
        if prop is not None:
            return text(prop)
    return None


def _object_prop(obj: Node | None, key: str) -> Node | None:
    if obj is None or obj.type != "object":
        return None
    for pair in obj.children:
        if pair.type == "pair" and text(pair.child_by_field_name("key")).strip("'\"") == key:
            return pair.child_by_field_name("value")
    return None


def _literal(node: Node | None) -> str | None:
    """Value of a string literal only (not `{variable}` placeholders)."""
    return string_value(node) if node is not None and node.type == "string" else None


def _config_http_call(name: str, args: list[Node], line: int) -> HttpCall | None:
    """A call that passes `{ url: "/...", method? }`, as generated OpenAPI clients do:

    hey-api:            (options.client ?? client).post({ url: "/api/v1/users/", ...options })
    openapi-ts-codegen: __request(OpenAPI, { method: "GET", url: "/api/v1/users/" })
    axios:              api.request({ method: "post", url: "/users" })
    """
    config = next(
        (a for a in args[:2] if a.type == "object" and _object_prop(a, "url") is not None), None
    )
    if config is None:
        return None
    url = string_value(_object_prop(config, "url"))
    if url is None or not (url.startswith("/") or "://" in url):
        return None
    verb = name.rsplit(".", 1)[-1].lstrip("_").lower()
    method = _literal(_object_prop(config, "method"))
    if verb in HTTP_VERBS - {"request"}:
        method = method or verb
    elif verb != "request" and method is None:
        return None  # e.g. navigate({ url }): no sign this is an HTTP call
    return HttpCall((method or "GET").upper(), url, "client", line)


class _Scanner:
    """Collects calls, JSX renders and HTTP calls inside one subtree."""

    def __init__(self, http_clients: set[str]) -> None:
        self.http_clients = http_clients
        self.calls: list[str] = []
        self.renders: list[str] = []
        self.http_calls: list[HttpCall] = []
        self.has_jsx = False

    def scan(self, root: Node) -> None:
        stack = [root]
        while stack:
            node = stack.pop()
            if node.type in JSX_TYPES:
                self.has_jsx = True
            if node.type in {"jsx_opening_element", "jsx_self_closing_element"}:
                name = text(node.child_by_field_name("name"))
                if name[:1].isupper():
                    self.renders.append(name)
            elif node.type == "call_expression":
                self._call(node)
            stack.extend(reversed(node.children))

    def _call(self, node: Node) -> None:
        func = node.child_by_field_name("function")
        name = callee_name(func)
        if not name:
            return
        self.calls.append(name)
        args = node.child_by_field_name("arguments")
        arg_nodes = [c for c in args.named_children if c.type != "comment"] if args else []
        first = arg_nodes[0] if arg_nodes else None
        second = arg_nodes[1] if len(arg_nodes) > 1 else None
        line = node.start_point[0] + 1

        if name == "fetch":
            method = string_value(_object_prop(second, "method")) or "GET"
            self.http_calls.append(HttpCall(method.upper(), string_value(first), "fetch", line))
            return
        if name == "axios":
            if first is not None and first.type == "object":
                url = string_value(_object_prop(first, "url"))
                method = string_value(_object_prop(first, "method")) or "GET"
            else:
                url = string_value(first)
                method = string_value(_object_prop(second, "method")) or "GET"
            self.http_calls.append(HttpCall(method.upper(), url, "axios", line))
            return
        config_call = _config_http_call(name, arg_nodes, line)
        if config_call is not None:
            self.http_calls.append(config_call)
            return
        if "." in name:
            receiver, verb = name.rsplit(".", 1)
            if verb not in HTTP_VERBS:
                return
            url = string_value(first)
            looks_like_url = url is not None and (url.startswith("/") or "://" in url)
            if receiver == "axios":
                self.http_calls.append(HttpCall(verb.upper(), url, "axios", line))
            elif receiver in self.http_clients or (
                CLIENT_NAME_RE.search(receiver) and looks_like_url
            ):
                self.http_calls.append(HttpCall(verb.upper(), url, "client", line))


def _unwrap_function(value: Node | None) -> Node | None:
    """`memo(() => ...)` / `forwardRef(function X() {...})` -> the inner function."""
    if value is None:
        return None
    if value.type in FUNCTION_TYPES:
        return value
    if value.type == "call_expression":
        fname = callee_name(value.child_by_field_name("function"))
        args = value.child_by_field_name("arguments")
        if fname in WRAPPERS and args is not None:
            for arg in args.named_children:
                inner = _unwrap_function(arg)
                if inner is not None:
                    return inner
    if value.type in {"as_expression", "satisfies_expression", "parenthesized_expression"}:
        return _unwrap_function(value.named_children[0] if value.named_children else None)
    return None


def _is_page_path(path: str) -> bool:
    p = PurePosixPath(path)
    dirs = {d.lower() for d in p.parts[:-1]}
    stem = p.stem
    return bool(dirs & PAGE_DIRS) or stem.endswith("Page") or stem in {"page", "+page"}


def _classify(name: str, scanner: _Scanner, is_class_component: bool, path: str) -> str:
    if HOOK_RE.match(name):
        return "hook"
    if name[:1].isupper() and (scanner.has_jsx or is_class_component):
        return "page" if _is_page_path(path) else "component"
    if scanner.http_calls:
        return "api_client"
    return "function"


def ts_file_role(path: str, symbols: list[Symbol]) -> str:
    p = PurePosixPath(path)
    dirs = {d.lower() for d in p.parts[:-1]}
    kinds = {s.kind for s in symbols}
    if ".test." in p.name or ".spec." in p.name or "__tests__" in dirs:
        return "test"
    for kind in ("page", "component", "hook", "api_client"):
        if kind in kinds:
            return kind
    if dirs & {"utils", "helpers", "lib"} or p.stem.lower() in {"utils", "helpers"}:
        return "util"
    if p.stem in {"types", "constants", "config"} or p.name.endswith(".d.ts"):
        return "config" if p.stem == "config" else "types"
    return "module"


class _FileParser:
    def __init__(self, path: str, source: bytes) -> None:
        self.path = path
        is_plain_ts = path.endswith((".ts", ".mts", ".cts"))
        self.tree = (_ts_parser if is_plain_ts else _tsx_parser).parse(source)
        self.parsed = ParsedFile(path=path, language="typescript")
        self.http_clients: set[str] = set()
        self.parsed.meta.update(default_export=None, http_clients=[])

    def run(self) -> ParsedFile:
        root = self.tree.root_node
        if root.has_error:
            self.parsed.errors.append("tree-sitter reported syntax errors (partial results)")
        # pass 1: find axios.create() instances so later calls on them count as HTTP
        for node in root.children:
            decl = (
                node.child_by_field_name("declaration") if node.type == "export_statement" else node
            )
            if decl is not None and decl.type in {"lexical_declaration", "variable_declaration"}:
                for d in decl.named_children:
                    if d.type == "variable_declarator":
                        value = d.child_by_field_name("value")
                        if value is not None and value.type == "call_expression":
                            fn = callee_name(value.child_by_field_name("function")) or ""
                            if fn.endswith(".create") or fn == "createClient":
                                self.http_clients.add(text(d.child_by_field_name("name")))
        self.parsed.meta["http_clients"] = sorted(self.http_clients)

        module_scanner = _Scanner(self.http_clients)
        for node in root.children:
            self._top_level(node, module_scanner)
        if module_scanner.calls or module_scanner.renders or module_scanner.http_calls:
            self.parsed.meta["module_level"] = {
                "calls": module_scanner.calls,
                "renders": module_scanner.renders,
            }
        self.parsed.role = ts_file_role(self.path, self.parsed.symbols)
        return self.parsed

    # ---- imports -------------------------------------------------------------
    def _import(self, node: Node) -> None:
        source = node.child_by_field_name("source")
        spec = string_value(source) or ""
        if not spec or spec.lower().endswith(ASSET_EXTS):
            return
        ref = ImportRef(spec=spec, line=node.start_point[0] + 1)
        ref.type_only = any(c.type == "type" for c in node.children)
        for clause in node.children:
            if clause.type != "import_clause":
                continue
            for part in clause.named_children:
                if part.type == "identifier":
                    ref.bindings[text(part)] = "default"
                elif part.type == "namespace_import":
                    ident = next((c for c in part.named_children if c.type == "identifier"), None)
                    ref.bindings[text(ident)] = "*"
                    ref.namespace = True
                elif part.type == "named_imports":
                    for spec_node in part.named_children:
                        if spec_node.type != "import_specifier":
                            continue
                        name = text(spec_node.child_by_field_name("name"))
                        alias = spec_node.child_by_field_name("alias")
                        ref.bindings[text(alias) if alias is not None else name] = name
        self.parsed.imports.append(ref)

    def _reexport(self, node: Node, source: Node) -> None:
        spec = string_value(source) or ""
        if not spec:
            return
        ref = ImportRef(spec=spec, line=node.start_point[0] + 1, is_reexport=True)
        ref.type_only = any(c.type == "type" for c in node.children)
        clause = next((c for c in node.named_children if c.type == "export_clause"), None)
        if clause is None:
            ns = next((c for c in node.named_children if c.type == "namespace_export"), None)
            if ns is not None:
                ident = next((c for c in ns.named_children if c.type == "identifier"), None)
                ref.bindings[text(ident)] = "*"
            else:
                ref.bindings["*"] = "*"  # export * from "./x"
        else:
            for spec_node in clause.named_children:
                if spec_node.type != "export_specifier":
                    continue
                name = text(spec_node.child_by_field_name("name"))
                alias = spec_node.child_by_field_name("alias")
                ref.bindings[text(alias) if alias is not None else name] = name
        self.parsed.imports.append(ref)

    # ---- declarations ----------------------------------------------------------
    def _top_level(self, node: Node, module_scanner: _Scanner) -> None:
        if node.type == "import_statement":
            self._import(node)
            return
        if node.type == "export_statement":
            source = node.child_by_field_name("source")
            if source is not None:
                self._reexport(node, source)
                return
            is_default = any(c.type == "default" for c in node.children)
            decl = node.child_by_field_name("declaration")
            if decl is not None:
                names = self._declaration(decl, module_scanner)
                if is_default and names:
                    self.parsed.meta["default_export"] = names[0]
                return
            value = node.child_by_field_name("value")
            if is_default and value is not None:
                if value.type == "identifier":
                    self.parsed.meta["default_export"] = text(value)
                else:
                    func = _unwrap_function(value)
                    if func is not None:
                        name = PurePosixPath(self.path).stem
                        name = name if name != "index" else PurePosixPath(self.path).parent.name
                        self._add_function(name or "default", func, node)
                        self.parsed.meta["default_export"] = name
                    else:
                        module_scanner.scan(value)
            return
        self._declaration(node, module_scanner)

    def _declaration(self, node: Node, module_scanner: _Scanner) -> list[str]:
        if node.type in {"function_declaration", "generator_function_declaration"}:
            name = text(node.child_by_field_name("name"))
            self._add_function(name, node, node)
            return [name]
        if node.type in {"class_declaration", "abstract_class_declaration"}:
            name = text(node.child_by_field_name("name"))
            heritage = next((c for c in node.children if c.type == "class_heritage"), None)
            is_component = bool(re.search(r"\b(Component|PureComponent)\b", text(heritage)))
            if not is_component and self._add_methods(name, node):
                # A service class (e.g. a generated `UsersService`): each method that makes
                # HTTP calls is its own symbol, so `UsersService.readUsers()` links to it.
                self._add_symbol(name, "class", _Scanner(self.http_clients), node)
                return [name]
            self._add_function(name, node, node, is_class_component=is_component)
            return [name]
        if node.type in {"lexical_declaration", "variable_declaration"}:
            names = []
            for decl in node.named_children:
                if decl.type != "variable_declarator":
                    continue
                name_node = decl.child_by_field_name("name")
                if name_node is None or name_node.type != "identifier":
                    continue
                name = text(name_node)
                value = decl.child_by_field_name("value")
                func = _unwrap_function(value)
                if func is not None:
                    self._add_function(name, func, decl)
                    names.append(name)
                elif value is not None and name not in self.http_clients:
                    # e.g. `export const usersApi = { list: () => api.get("/users") }`
                    scanner = _Scanner(self.http_clients)
                    scanner.scan(value)
                    if scanner.http_calls:
                        self._add_symbol(name, "api_client", scanner, decl)
                        names.append(name)
                    else:
                        module_scanner.calls += scanner.calls
                        module_scanner.renders += scanner.renders
            return names
        if node.type in {
            "interface_declaration", "type_alias_declaration", "enum_declaration", "comment",
        }:  # fmt: skip
            return []
        module_scanner.scan(node)
        return []

    def _add_methods(self, class_name: str, cls: Node) -> bool:
        """Add `Class.method` symbols for methods that make HTTP calls. True if any did."""
        body = cls.child_by_field_name("body")
        methods = []
        for member in body.named_children if body is not None else []:
            if member.type != "method_definition":
                continue
            scanner = _Scanner(self.http_clients)
            scanner.scan(member)
            if scanner.http_calls:
                methods.append((text(member.child_by_field_name("name")), scanner, member))
        for method, scanner, member in methods:
            self._add_symbol(f"{class_name}.{method}", "api_client", scanner, member)
        return bool(methods)

    def _add_function(
        self, name: str, body: Node, span: Node, is_class_component: bool = False
    ) -> None:
        scanner = _Scanner(self.http_clients)
        scanner.scan(body)
        kind = _classify(name, scanner, is_class_component, self.path)
        self._add_symbol(name, kind, scanner, span)

    def _add_symbol(self, name: str, kind: str, scanner: _Scanner, span: Node) -> None:
        self.parsed.symbols.append(
            Symbol(
                name=name,
                kind=kind,
                line=span.start_point[0] + 1,
                end_line=span.end_point[0] + 1,
                calls=scanner.calls,
                renders=scanner.renders,
                http_calls=scanner.http_calls,
            )
        )


def parse_typescript(path: str, source: str) -> ParsedFile:
    return _FileParser(path, source.encode("utf-8")).run()
