from app.analysis.model import ImportRef, ParsedFile, Symbol
from app.analysis.resolve import (
    _strip_json_comments,
    follow_barrel,
    load_tsconfigs,
    resolve_all,
)


def test_strip_json_comments_keeps_slash_star_inside_strings():
    src = '{ // c\n "paths": {"@/*": ["./src/*"]}, /* block */ "a": [1,], }'
    assert _strip_json_comments(src).replace(" ", "") == '{\n"paths":{"@/*":["./src/*"]},"a":[1]}'


def test_tsconfig_extends_and_paths():
    configs = load_tsconfigs(
        {
            "web/tsconfig.base.json": '{"compilerOptions": {"baseUrl": ".", "paths": {"~/*": ["lib/*"]}}}',
            "web/tsconfig.json": '{"extends": "./tsconfig.base.json"}',
        }
    )
    assert configs["web"].paths == {"~/*": ["lib/*"]}
    assert configs["web"].base_url == "."


def _ts(path, *refs, symbols=()):
    return ParsedFile(
        path=path,
        language="typescript",
        imports=list(refs),
        symbols=[Symbol(n, "component", 1, 1) for n in symbols],
    )


def test_typescript_resolution_relative_alias_index_and_external():
    files = {
        "web/src/App.tsx": _ts(
            "web/src/App.tsx",
            ImportRef("./ui", 1),
            ImportRef("@/lib/util.js", 2),
            ImportRef("react", 3),
            ImportRef("@/nope", 4),
        ),
        "web/src/ui/index.ts": _ts("web/src/ui/index.ts"),
        "web/src/lib/util.ts": _ts("web/src/lib/util.ts"),
    }
    resolve_all(files, {"web/tsconfig.json": '{"compilerOptions":{"paths":{"@/*":["./src/*"]}}}'})
    refs = files["web/src/App.tsx"].imports
    assert refs[0].resolved == "web/src/ui/index.ts"
    assert refs[1].resolved == "web/src/lib/util.ts"  # ESM ".js" -> ".ts"
    assert refs[2].external and refs[2].resolved is None
    assert not refs[3].external and refs[3].resolved is None  # alias, but missing: unresolved


def test_python_resolution():
    def py(path, *refs):
        return ParsedFile(path=path, language="python", imports=list(refs))

    files = {
        "be/app/main.py": py(
            "be/app/main.py",
            ImportRef("app.api", 1, bindings={"users": "users"}),
            ImportRef(".models", 2, bindings={"User": "User"}),
            ImportRef("fastapi", 3, bindings={"FastAPI": "FastAPI"}),
            ImportRef("app.missing", 4, bindings={"x": "x"}),
        ),
        "be/app/__init__.py": py("be/app/__init__.py"),
        "be/app/models.py": py("be/app/models.py"),
        "be/app/api/__init__.py": py("be/app/api/__init__.py"),
        "be/app/api/users.py": py("be/app/api/users.py"),
    }
    resolve_all(files, {})
    refs = files["be/app/main.py"].imports
    assert refs[0].resolved == "be/app/api/__init__.py"
    assert refs[0].submodules == {"users": "be/app/api/users.py"}
    assert refs[1].resolved == "be/app/models.py"
    assert refs[2].external
    assert refs[3].resolved is None and not refs[3].external


def test_follow_barrel_through_renamed_and_star_exports():
    files = {
        "ui/index.ts": _ts(
            "ui/index.ts",
            ImportRef(
                "./Card", 1, bindings={"Card": "default"}, resolved="ui/Card.tsx", is_reexport=True
            ),
            ImportRef(
                "./forms", 2, bindings={"*": "*"}, resolved="ui/forms/index.ts", is_reexport=True
            ),
        ),
        "ui/Card.tsx": _ts("ui/Card.tsx", symbols=["CardImpl"]),
        "ui/forms/index.ts": _ts(
            "ui/forms/index.ts",
            ImportRef(
                "./Input",
                1,
                bindings={"Input": "Input"},
                resolved="ui/forms/Input.tsx",
                is_reexport=True,
            ),
        ),
        "ui/forms/Input.tsx": _ts("ui/forms/Input.tsx", symbols=["Input"]),
    }
    files["ui/Card.tsx"].meta["default_export"] = "CardImpl"
    assert follow_barrel(files, "ui/index.ts", "Card") == ("ui/Card.tsx", "CardImpl")
    assert follow_barrel(files, "ui/index.ts", "Input") == ("ui/forms/Input.tsx", "Input")
    assert follow_barrel(files, "ui/index.ts", "Nope") is None


def test_plain_folder_does_not_shadow_installed_package():
    files = {
        "app/alembic/env.py": ParsedFile(
            path="app/alembic/env.py",
            language="python",
            imports=[ImportRef("alembic", 1, bindings={"op": "op"})],
        )
    }
    resolve_all(files, {})
    assert files["app/alembic/env.py"].imports[0].external
