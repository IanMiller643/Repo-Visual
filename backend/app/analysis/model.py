"""Plain data classes produced by the parsers and consumed by the graph builder.

Parsers never touch the graph directly: they turn one file of text into a
``ParsedFile``. The graph builder then links ParsedFiles together.
"""

from dataclasses import dataclass, field


@dataclass
class ImportRef:
    """One import statement (or re-export) found in a file."""

    spec: str  # the raw module specifier: "./api", "@/hooks/useUser", "app.models", "..core"
    line: int
    # local name -> name in the target module. "default" and "*" are special.
    bindings: dict[str, str] = field(default_factory=dict)
    resolved: str | None = None  # repo-relative path of the target file, when found
    # Python only: `from pkg import mod` where `mod` is itself a file.
    submodules: dict[str, str] = field(default_factory=dict)  # local name -> path
    external: bool = False  # a third-party package (react, fastapi, ...)
    confidence: str = "confirmed"  # "confirmed" or "inferred"
    type_only: bool = False  # `import type ...` or inside `if TYPE_CHECKING:`
    lazy: bool = False  # imported inside a function body (not at import time)
    is_reexport: bool = False  # `export { X } from "./X"` / `export * from "./Y"`
    namespace: bool = False  # `import * as api` / `import app.models as m`


@dataclass
class HttpCall:
    method: str
    url: str | None  # e.g. "/users/{id}"; "{API_URL}" marks a non-literal piece
    via: str  # "fetch", "axios", or "client"
    line: int


@dataclass
class DbOp:
    op: str  # "read" or "write"
    model: str  # ORM class name as written in the code
    line: int


@dataclass
class Symbol:
    """A named, top-level thing in a file: a component, route, schema, ..."""

    name: str
    kind: str  # component, page, hook, api_client, route, schema, orm_model, service, function, ...
    line: int
    end_line: int
    calls: list[str] = field(default_factory=list)  # "useUser", "crud.create_user"
    renders: list[str] = field(default_factory=list)  # JSX tags: "UserCard"
    http_calls: list[HttpCall] = field(default_factory=list)
    db_ops: list[DbOp] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


@dataclass
class ParsedFile:
    path: str  # repo-relative, always with forward slashes
    language: str  # "python" or "typescript"
    imports: list[ImportRef] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    role: str = "module"
    meta: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def symbol(self, name: str) -> Symbol | None:
        for s in self.symbols:
            if s.name == name:
                return s
        return None
