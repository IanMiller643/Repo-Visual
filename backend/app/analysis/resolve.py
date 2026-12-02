"""Turns import specifiers ("./api", "@/hooks/x", "app.models") into repo file paths."""

import json
import posixpath
import re
from dataclasses import dataclass, field

from app.analysis.model import ImportRef, ParsedFile

TS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")


def _dirs_of(paths: set[str]) -> set[str]:
    dirs = {""}
    for p in paths:
        d = posixpath.dirname(p)
        while d and d not in dirs:
            dirs.add(d)
            d = posixpath.dirname(d)
    return dirs


def _ancestors(path: str) -> list[str]:
    """Directories containing `path`, nearest first, ending with "" (repo root)."""
    out = []
    d = posixpath.dirname(path)
    while d:
        out.append(d)
        d = posixpath.dirname(d)
    out.append("")
    return out


def _join(*parts: str) -> str:
    joined = posixpath.normpath(posixpath.join(*[p for p in parts if p]))
    return "" if joined == "." else joined


# ---------------------------------------------------------------- Python


def resolve_python(ref: ImportRef, importer: str, files: set[str], dirs: set[str]) -> None:
    def module_file(base: str) -> str | None:
        if base + ".py" in files:
            return base + ".py"
        init = _join(base, "__init__.py")
        if init in files:
            return init
        return None

    spec = ref.spec
    level = len(spec) - len(spec.lstrip("."))
    rest = spec[level:]

    if level:
        base = posixpath.dirname(importer)
        for _ in range(level - 1):
            base = posixpath.dirname(base)
        roots = [base]
        rel = rest.replace(".", "/")
    else:
        roots = _ancestors(importer)
        rel = rest.replace(".", "/")

    for root in roots:
        target = _join(root, rel)
        found = module_file(target) if target else None
        # `from pkg import submodule` (only meaningful for `from ... import`)
        subs = {}
        if not ref.namespace and (target in dirs):
            for local, name in ref.bindings.items():
                sub = module_file(_join(target, name))
                if sub:
                    subs[local] = sub
        if found or subs:
            ref.resolved = found
            ref.submodules = subs
            return

    # Only call it "our code, but missing" when a real local package/module of that name
    # exists. A bare folder (e.g. `alembic/` holding migrations) doesn't shadow the
    # installed `alembic` package.
    first = rest.split(".")[0] if rest else ""
    looks_local = level > 0 or any(
        _join(root, first, "__init__.py") in files or _join(root, first + ".py") in files
        for root in _ancestors(importer)
        if first
    )
    if looks_local:
        ref.resolved = None  # honest gap: looks like our code but we couldn't find it
    else:
        ref.external = True


# ---------------------------------------------------------------- TypeScript


def _strip_json_comments(src: str) -> str:
    """Remove // and /* */ comments that are outside strings, plus trailing commas."""
    out, i, n, in_str = [], 0, len(src), False
    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
        elif src.startswith("/*", i):
            end = src.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(ch)
            i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


@dataclass
class TsConfig:
    dir: str
    base_url: str | None = None
    paths: dict[str, list[str]] = field(default_factory=dict)


def load_tsconfigs(raw_configs: dict[str, str]) -> dict[str, TsConfig]:
    """raw_configs: repo path of tsconfig*.json -> file text. Returns dir -> merged config."""
    parsed: dict[str, dict] = {}
    for path, content in raw_configs.items():
        try:
            parsed[path] = json.loads(_strip_json_comments(content))
        except (json.JSONDecodeError, ValueError):
            continue

    def options(path: str, depth: int = 0) -> dict:
        data = parsed.get(path, {})
        opts: dict = {}
        ext = data.get("extends")
        if isinstance(ext, str) and ext.startswith(".") and depth < 5:
            parent = _join(posixpath.dirname(path), ext)
            if not parent.endswith(".json"):
                parent += ".json"
            opts.update(options(parent, depth + 1))
        opts.update(data.get("compilerOptions") or {})
        return opts

    result: dict[str, TsConfig] = {}
    for path in sorted(parsed):  # tsconfig.app.json sorts before tsconfig.json
        directory = posixpath.dirname(path)
        cfg = result.setdefault(directory, TsConfig(dir=directory))
        opts = options(path)
        if opts.get("baseUrl") and cfg.base_url is None:
            cfg.base_url = opts["baseUrl"]
        for pattern, targets in (opts.get("paths") or {}).items():
            if isinstance(targets, list):
                cfg.paths.setdefault(pattern, targets)
    return result


def _try_ts_file(base: str, files: set[str]) -> str | None:
    if base in files and base.endswith(TS_EXTS):
        return base
    stem = base
    for js_ext in (".js", ".jsx", ".mjs"):
        if base.endswith(js_ext):  # ESM style: import "./x.js" really means x.ts
            stem = base[: -len(js_ext)]
            break
    for ext in TS_EXTS:
        if stem + ext in files:
            return stem + ext
    for ext in TS_EXTS:
        candidate = _join(base, "index" + ext)
        if candidate in files:
            return candidate
    return None


def resolve_typescript(
    ref: ImportRef, importer: str, files: set[str], dirs: set[str], tsconfigs: dict[str, TsConfig]
) -> None:
    spec = ref.spec
    if spec.startswith("."):
        ref.resolved = _try_ts_file(_join(posixpath.dirname(importer), spec), files)
        return

    matched_alias = False
    for directory in _ancestors(importer):
        cfg = tsconfigs.get(directory)
        if cfg is None:
            continue
        base = _join(cfg.dir, cfg.base_url or ".")
        for pattern, targets in cfg.paths.items():
            if pattern.endswith("*"):
                prefix = pattern[:-1]
                if not spec.startswith(prefix):
                    continue
                captured = spec[len(prefix) :]
            elif pattern == spec:
                captured = ""
            else:
                continue
            matched_alias = True
            for target in targets:
                found = _try_ts_file(_join(base, target.replace("*", captured)), files)
                if found:
                    ref.resolved = found
                    return
        if cfg.base_url:
            found = _try_ts_file(_join(base, spec), files)
            if found:
                ref.resolved = found
                return
        break  # only the nearest tsconfig applies

    if spec.startswith(("@/", "~/")):
        # Common Vite alias with no tsconfig entry we could read: guess "<project>/src/".
        matched_alias = True
        for directory in _ancestors(importer):
            src = _join(directory, "src")
            if src in dirs:
                found = _try_ts_file(_join(src, spec[2:]), files)
                if found:
                    ref.resolved = found
                    ref.confidence = "inferred"
                    return
                break

    if not matched_alias:
        ref.external = True


# ---------------------------------------------------------------- whole repo


def resolve_all(parsed_files: dict[str, ParsedFile], tsconfig_texts: dict[str, str]) -> None:
    files = set(parsed_files)
    dirs = _dirs_of(files)
    tsconfigs = load_tsconfigs(tsconfig_texts)
    for path, pf in parsed_files.items():
        for ref in pf.imports:
            if pf.language == "python":
                resolve_python(ref, path, files, dirs)
            else:
                resolve_typescript(ref, path, files, dirs, tsconfigs)


def follow_barrel(
    parsed_files: dict[str, ParsedFile], path: str, name: str, depth: int = 0
) -> tuple[str, str] | None:
    """Find (file, name) that really defines `name`, following re-export chains.

    TypeScript barrels use `export { X } from "./X"` / `export * from "./Y"`.
    Python packages re-export by importing into `__init__.py`.
    """
    pf = parsed_files.get(path)
    if pf is None or depth > 8:
        return None
    if name == "default":
        default = pf.meta.get("default_export")
        if default:
            return (path, default)
    elif pf.symbol(name) is not None or name in pf.meta.get("routers", {}):
        return (path, name)
    for ref in pf.imports:
        reexports = ref.is_reexport or pf.language == "python"
        if not reexports:
            continue
        if pf.language == "python" and name in ref.submodules:
            return None  # it's a module, not a symbol
        if not ref.resolved:
            continue
        if name in ref.bindings and ref.bindings[name] != "*":
            return follow_barrel(parsed_files, ref.resolved, ref.bindings[name], depth + 1)
        if ref.bindings.get("*") == "*" and "*" in ref.bindings:
            found = follow_barrel(parsed_files, ref.resolved, name, depth + 1)
            if found:
                return found
    return None
