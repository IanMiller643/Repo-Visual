"""Reads one Python file as text with the `ast` module and labels what it finds.

Nothing here imports or runs the analyzed code: `ast.parse` only builds a tree
describing the source text.
"""

import ast
import re
from pathlib import PurePosixPath

from app.analysis.model import DbOp, ImportRef, ParsedFile, Symbol

HTTP_METHODS = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "options",
    "head",
    "api_route",
    "websocket",
}
ROUTER_FACTORIES = {"FastAPI", "APIRouter"}
SESSION_NAMES = {"session", "db", "db_session", "sess", "async_session"}
SESSION_READ = {"query", "get", "exec", "execute", "scalars", "scalar", "scalar_one", "refresh"}
SESSION_WRITE = {"add", "add_all", "delete", "merge", "commit", "flush", "bulk_save_objects"}
SQL_READ_FUNCS = {"select"}
SQL_WRITE_FUNCS = {"insert", "update", "delete"}
SERVICE_DIRS = {"services", "service", "crud", "repositories", "repository"}


def dotted_name(node: ast.AST) -> str | None:
    """`a.b.c` -> "a.b.c"; anything else (calls, subscripts) -> None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def last_name(node: ast.AST) -> str | None:
    name = dotted_name(node)
    return name.rsplit(".", 1)[-1] if name else None


def str_const(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def keyword(call: ast.Call, name: str) -> ast.AST | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def names_in(node: ast.AST | None) -> list[str]:
    """All capitalized identifiers in an annotation, e.g. list[UserOut] -> [UserOut]."""
    if node is None:
        return []
    found = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id[:1].isupper():
            found.append(sub.id)
        elif isinstance(sub, ast.Attribute) and sub.attr[:1].isupper():
            found.append(sub.attr)
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            # string annotations: "UserOut"
            text = sub.value.strip()
            if text.isidentifier() and text[:1].isupper():
                found.append(text)
    return found


def is_type_checking(test: ast.AST) -> bool:
    return dotted_name(test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}


class _ImportCollector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.imports: list[ImportRef] = []
        self._type_only = 0
        self._func_depth = 0

    def visit_If(self, node: ast.If) -> None:
        if is_type_checking(node.test):
            self._type_only += 1
            for child in node.body:
                self.visit(child)
            self._type_only -= 1
            for child in node.orelse:
                self.visit(child)
        else:
            self.generic_visit(node)

    def _visit_func(self, node: ast.AST) -> None:
        self._func_depth += 1
        self.generic_visit(node)
        self._func_depth -= 1

    visit_FunctionDef = _visit_func
    visit_AsyncFunctionDef = _visit_func

    def _ref(self, spec: str, line: int) -> ImportRef:
        return ImportRef(
            spec=spec, line=line, type_only=self._type_only > 0, lazy=self._func_depth > 0
        )

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            ref = self._ref(alias.name, node.lineno)
            ref.namespace = True
            if alias.asname:
                ref.bindings[alias.asname] = alias.name
            else:
                # `import a.b` binds the name `a`
                ref.bindings[alias.name.split(".")[0]] = alias.name.split(".")[0]
            self.imports.append(ref)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        spec = "." * node.level + (node.module or "")
        ref = self._ref(spec, node.lineno)
        for alias in node.names:
            ref.bindings[alias.asname or alias.name] = alias.name
        self.imports.append(ref)


class _BodyScanner(ast.NodeVisitor):
    """Looks inside a function body for calls and database operations."""

    def __init__(self, session_params: set[str]) -> None:
        self.calls: list[str] = []
        self.db_ops: list[DbOp] = []
        self.session_calls: list[int] = []
        self.session_names = SESSION_NAMES | session_params
        self._var_models: dict[str, str] = {}

    def visit_Assign(self, node: ast.Assign) -> None:
        # user = User(...)  -> remember that `user` holds a `User` instance
        # item = session.get(Item, id)  -> `item` holds an `Item` loaded from the DB
        if isinstance(node.value, ast.Call):
            call = node.value
            cls = last_name(call.func)
            if not (cls and cls[:1].isupper()):
                is_session_get = (
                    isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name)
                    and call.func.value.id in self.session_names
                    and call.func.attr == "get"
                )
                cls = self._model_of(call.args[0]) if is_session_get and call.args else None
            if cls and cls[:1].isupper():
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self._var_models[target.id] = cls
        self.generic_visit(node)

    def _model_of(self, node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            if node.id in self._var_models:
                return self._var_models[node.id]
            return node.id if node.id[:1].isupper() else None
        if isinstance(node, ast.Call):
            cls = last_name(node.func)
            return cls if cls and cls[:1].isupper() else None
        if isinstance(node, ast.Attribute):  # select(User.id)
            base = dotted_name(node.value)
            if base and base[:1].isupper():
                return base.rsplit(".", 1)[-1]
        return None

    def visit_Call(self, node: ast.Call) -> None:
        name = dotted_name(node.func)
        if name:
            self.calls.append(name)
        func = node.func
        on_session = False
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            receiver, method = func.value.id, func.attr
            on_session = receiver in self.session_names
            if on_session:
                self.session_calls.append(node.lineno)
                if method in SESSION_WRITE:
                    for arg in node.args:
                        model = self._model_of(arg)
                        if model:
                            self.db_ops.append(DbOp("write", model, node.lineno))
                elif method in SESSION_READ and method != "exec" and method != "execute":
                    if node.args:
                        model = self._model_of(node.args[0])
                        if model:
                            self.db_ops.append(DbOp("read", model, node.lineno))
        fname = last_name(func)
        if not on_session and fname in SQL_READ_FUNCS | SQL_WRITE_FUNCS and node.args:
            model = self._model_of(node.args[0])
            if model:
                op = "read" if fname in SQL_READ_FUNCS else "write"
                self.db_ops.append(DbOp(op, model, node.lineno))
        self.generic_visit(node)


def _session_params(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = func.args
    params = args.posonlyargs + args.args + args.kwonlyargs
    defaults: list[ast.AST | None] = [None] * (
        len(args.posonlyargs + args.args) - len(args.defaults)
    )
    defaults += list(args.defaults) + list(args.kw_defaults)
    found = set()
    for param, default in zip(params, defaults, strict=False):
        annotation = ast.unparse(param.annotation) if param.annotation else ""
        depends_target = ""
        if isinstance(default, ast.Call) and last_name(default.func) == "Depends" and default.args:
            depends_target = dotted_name(default.args[0]) or ""
        if (
            "Session" in annotation
            or param.arg in SESSION_NAMES
            or "get_db" in depends_target
            or "session" in depends_target.lower()
        ):
            found.add(param.arg)
    return found


def _route_info(decorator: ast.AST) -> dict | None:
    if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)):
        return None
    method = decorator.func.attr
    router = dotted_name(decorator.func.value)
    if method not in HTTP_METHODS or not router:
        return None
    path = str_const(decorator.args[0]) if decorator.args else str_const(keyword(decorator, "path"))
    if path is None:
        return None
    methods = [method.upper()]
    if method == "api_route":
        listed = keyword(decorator, "methods")
        methods = (
            [str_const(e) or "?" for e in listed.elts]
            if isinstance(listed, ast.List | ast.Tuple)
            else ["GET"]
        )
    response_model = keyword(decorator, "response_model")
    return {
        "router": router,
        "methods": methods,
        "path": path,
        "response_model": names_in(response_model),
    }


def _function_symbol(
    func: ast.FunctionDef | ast.AsyncFunctionDef, path: str, in_service_dir: bool
) -> Symbol:
    session_params = _session_params(func)
    scanner = _BodyScanner(session_params)
    for stmt in func.body:
        scanner.visit(stmt)

    route = None
    for dec in func.decorator_list:
        route = _route_info(dec)
        if route:
            break

    schema_refs: list[str] = []
    for arg in func.args.args + func.args.kwonlyargs:
        schema_refs += names_in(arg.annotation)
    schema_refs += names_in(func.returns)

    if route:
        kind = "route"
        schema_refs = route["response_model"] + schema_refs
    elif in_service_dir and not func.name.startswith("_"):
        kind = "service"
    else:
        kind = "function"

    meta: dict = {
        "schema_refs": sorted(set(schema_refs)),
        "session_params": sorted(session_params),
        "session_call_lines": scanner.session_calls,
        "async": isinstance(func, ast.AsyncFunctionDef),
    }
    if route:
        meta.update(router=route["router"], methods=route["methods"], local_path=route["path"])
    return Symbol(
        name=func.name,
        kind=kind,
        line=func.lineno,
        end_line=func.end_lineno or func.lineno,
        calls=scanner.calls,
        db_ops=scanner.db_ops,
        meta=meta,
    )


def _class_symbol(cls: ast.ClassDef, orm_bases: set[str]) -> Symbol:
    bases = [last_name(b) or "" for b in cls.bases]
    table_kw = any(
        kw.arg == "table" and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in cls.keywords
    )
    tablename = None
    for stmt in cls.body:
        if isinstance(stmt, ast.Assign | ast.AnnAssign):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            if any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in targets):
                tablename = str_const(stmt.value)

    if "DeclarativeBase" in bases or "DeclarativeBaseNoMeta" in bases:
        kind = "orm_base"
    elif table_kw:  # SQLModel: `class User(UserBase, table=True)` is a table, whatever the base
        kind = "orm_model"
    elif "SQLModel" in bases:
        kind = "schema"
    elif tablename or any(b in orm_bases for b in bases):
        kind = "orm_model"
    elif "BaseModel" in bases:
        kind = "schema"
    else:
        kind = "class"  # may be upgraded later if its base turns out to be a schema/model

    return Symbol(
        name=cls.name,
        kind=kind,
        line=cls.lineno,
        end_line=cls.end_lineno or cls.lineno,
        meta={
            "bases": bases,
            "table_kw": table_kw,
            "tablename": tablename,
            "fields": _class_fields(cls),
        },
    )


COLUMN_CALLS = {"Field", "Column", "mapped_column"}
RELATIONSHIP_CALLS = {"Relationship", "relationship"}
TYPE_WRAPPERS = {"Mapped", "Optional", "list", "List", "set", "Set", "ClassVar", "Annotated"}


def _is_true(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _short_type(node: ast.AST) -> str:
    """`Mapped[uuid.UUID | None]` -> "UUID"; `sa.String(50)` -> "String(50)"."""
    if isinstance(node, ast.Subscript) and last_name(node.value) in {"Mapped", "Optional"}:
        return _short_type(node.slice)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):  # X | None
        parts = [p for p in (node.left, node.right) if not _is_none(p)]
        if len(parts) == 1:
            return _short_type(parts[0])
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.replace(" | None", "")
    return re.sub(r"\b\w+\.", "", ast.unparse(node))  # drop module prefixes: uuid.UUID -> UUID


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _model_in(annotation: ast.AST | None) -> str | None:
    """The model a relationship points at: `list["Item"]`, `Mapped["User | None"]` -> name."""
    for name in names_in(annotation):
        if name not in TYPE_WRAPPERS:
            return name
    for sub in ast.walk(annotation) if annotation is not None else []:
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            head = sub.value.split("|")[0].strip()
            if head.isidentifier() and head[:1].isupper():
                return head
    return None


def _class_fields(cls: ast.ClassDef) -> list[dict]:
    """Columns and relationships declared in a class body (SQLModel or SQLAlchemy style).

    Inherited fields are merged in later by the graph builder, which can follow base classes
    into other files.
    """
    fields = []
    for stmt in cls.body:
        annotation: ast.AST | None = None
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            name, annotation, value = stmt.target.id, stmt.annotation, stmt.value
            if last_name(annotation) == "ClassVar" or (
                isinstance(annotation, ast.Subscript) and last_name(annotation.value) == "ClassVar"
            ):
                continue
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and isinstance(stmt.value, ast.Call)
            and last_name(stmt.value.func) in COLUMN_CALLS | RELATIONSHIP_CALLS
        ):  # old-style SQLAlchemy: `id = Column(Integer, primary_key=True)`
            name, value = stmt.targets[0].id, stmt.value
        else:
            continue
        if name.startswith("__") or name == "model_config":
            continue
        call = value if isinstance(value, ast.Call) else None
        func = last_name(call.func) if call is not None else None
        field: dict = {"name": name, "line": stmt.lineno}

        if call is not None and func in RELATIONSHIP_CALLS:
            first = call.args[0] if call.args else None
            target = str_const(first) or (last_name(first) if first is not None else None)
            back = str_const(keyword(call, "back_populates")) or str_const(keyword(call, "backref"))
            annotation_text = ast.unparse(annotation) if annotation is not None else ""
            field.update(
                relationship=True,
                target=target or _model_in(annotation),
                many=any(f"{w}[" in annotation_text for w in ("list", "List", "set", "Set")),
            )
            if back:
                field["back_populates"] = back
            fields.append(field)
            continue

        type_node = annotation
        if type_node is None and call is not None:  # Column(Integer, ForeignKey("user.id"))
            type_node = next(
                (a for a in call.args if last_name(getattr(a, "func", a)) != "ForeignKey"), None
            )
        field["type"] = _short_type(type_node) if type_node is not None else "?"
        if call is not None:
            if _is_true(keyword(call, "primary_key")):
                field["pk"] = True
            if _is_true(keyword(call, "unique")):
                field["unique"] = True
            fk = str_const(keyword(call, "foreign_key"))
            for sub in ast.walk(call):
                if fk is None and isinstance(sub, ast.Call) and last_name(sub.func) == "ForeignKey":
                    fk = str_const(sub.args[0]) if sub.args else None
            if fk:
                field["fk"] = fk
        annotation_text = ast.unparse(annotation) if annotation is not None else ""
        nullable_kw = keyword(call, "nullable") if call is not None else None
        if isinstance(nullable_kw, ast.Constant):
            field["nullable"] = nullable_kw.value is True
        else:
            field["nullable"] = "None" in annotation_text or "Optional" in annotation_text
        fields.append(field)
    return fields


def _scan_module_calls(tree: ast.Module) -> tuple[dict[str, dict], list[dict], set[str]]:
    """Find router objects, include_router calls, and `Base = declarative_base()`."""
    routers: dict[str, dict] = {}
    includes: list[dict] = []
    orm_bases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            factory = last_name(node.value.func)
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                if factory in ROUTER_FACTORIES:
                    routers[target.id] = {
                        "prefix": _prefix_value(keyword(node.value, "prefix")),
                        "is_app": factory == "FastAPI",
                    }
                elif factory in {"declarative_base", "as_declarative"}:
                    orm_bases.add(target.id)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "include_router" and node.args:
                includes.append(
                    {
                        "parent": dotted_name(node.func.value),
                        "target": dotted_name(node.args[0]),
                        "prefix": _prefix_value(keyword(node, "prefix")),
                        "line": node.lineno,
                    }
                )
    return routers, includes, orm_bases


def _prefix_value(node: ast.AST | None) -> str:
    """A router prefix: "/users", or "/{API_V1_STR}" when it comes from a variable."""
    if node is None:
        return ""
    value = str_const(node)
    if value is not None:
        return value
    name = dotted_name(node)
    if name:
        return "/{" + name.rsplit(".", 1)[-1] + "}"
    if isinstance(node, ast.JoinedStr):  # f"{settings.API}/v1"
        parts = []
        for piece in node.values:
            if isinstance(piece, ast.Constant):
                parts.append(str(piece.value))
            elif isinstance(piece, ast.FormattedValue):
                parts.append("{" + (last_name(piece.value) or "expr") + "}")
        return "".join(parts)
    return "/{prefix}"


def python_file_role(path: str, symbols: list[Symbol]) -> str:
    p = PurePosixPath(path)
    parts = {part.lower() for part in p.parts[:-1]}
    kinds = {s.kind for s in symbols}
    if p.name.startswith("test_") or p.name.endswith("_test.py") or "tests" in parts:
        return "test"
    if "route" in kinds:
        return "routes"
    if "orm_model" in kinds:
        return "models"
    if "schema" in kinds:
        return "schemas"
    if "service" in kinds or parts & SERVICE_DIRS:
        return "service"
    if parts & {"utils", "helpers", "lib"} or p.stem in {"utils", "helpers"}:
        return "util"
    if p.stem in {"config", "settings"}:
        return "config"
    return "module"


def _path_constants(tree: ast.Module) -> dict[str, str]:
    """UPPER_CASE string constants that look like URL paths, at module or class level.

    e.g. `API_V1_STR: str = "/api/v1"` in a Settings class, so a router mounted with
    `prefix=settings.API_V1_STR` gets its real path.
    """
    found: dict[str, str] = {}
    bodies = [tree.body] + [n.body for n in tree.body if isinstance(n, ast.ClassDef)]
    for body in bodies:
        for stmt in body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target, value = stmt.targets[0], stmt.value
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                target, value = stmt.target, stmt.value
            else:
                continue
            text = str_const(value)
            if isinstance(target, ast.Name) and target.id.isupper() and text and text[:1] == "/":
                found[target.id] = text
    return found


def parse_python(path: str, source: str) -> ParsedFile:
    parsed = ParsedFile(path=path, language="python")
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        parsed.errors.append(f"SyntaxError: {exc.msg} (line {exc.lineno})")
        return parsed

    collector = _ImportCollector()
    collector.visit(tree)
    parsed.imports = collector.imports

    routers, includes, orm_bases = _scan_module_calls(tree)
    parsed.meta.update(routers=routers, includes=includes, orm_bases=sorted(orm_bases))
    parsed.meta["path_constants"] = _path_constants(tree)

    dirs = {part.lower() for part in PurePosixPath(path).parts[:-1]}
    stem = PurePosixPath(path).stem.lower()
    in_service_dir = bool(dirs & SERVICE_DIRS) or "service" in stem or stem == "crud"

    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            parsed.symbols.append(_function_symbol(node, path, in_service_dir))
        elif isinstance(node, ast.ClassDef):
            parsed.symbols.append(_class_symbol(node, orm_bases))

    parsed.role = python_file_role(path, parsed.symbols)
    return parsed
