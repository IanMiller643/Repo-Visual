from textwrap import dedent

from app.analysis.ts_parser import parse_typescript


def parse(src: str, path: str = "src/components/X.tsx"):
    return parse_typescript(path, dedent(src))


def test_components_hooks_and_renders():
    pf = parse(
        """
        import React, { memo } from "react";
        import Card from "./Card";
        import * as api from "../api";

        export function List() { return <ul><Card /><Card.Body /></ul>; }
        export const Row = memo(() => <li />);
        export function useThing() { return api.load(); }
        const helper = () => 42;
        export default List;
        """
    )
    kinds = {s.name: s.kind for s in pf.symbols}
    assert kinds == {
        "List": "component",
        "Row": "component",
        "useThing": "hook",
        "helper": "function",
    }
    assert pf.symbol("List").renders == ["Card", "Card.Body"]
    assert "api.load" in pf.symbol("useThing").calls
    assert pf.meta["default_export"] == "List"
    specs = {r.spec: r.bindings for r in pf.imports}
    assert specs["./Card"] == {"Card": "default"}
    assert specs["../api"] == {"api": "*"}


def test_pages_are_detected_by_folder():
    pf = parse("export default function Users() { return <div/>; }", "src/pages/Users.tsx")
    assert pf.symbol("Users").kind == "page"
    assert pf.role == "page"


def test_http_calls_fetch_axios_and_clients():
    pf = parse(
        """
        import axios from "axios";
        const http = axios.create({ baseURL: "/api" });
        export async function save(id: number) {
          await fetch(`/api/items/${id}`, { method: "PUT" });
          await axios.post("/api/items");
          return (await http.get<Item>(`/items/${id}`)).data;
        }
        export const usersApi = { list: () => http.get("/users") };
        """,
        "src/api/items.ts",
    )
    save = pf.symbol("save")
    assert save.kind == "api_client"
    assert [(c.method, c.url, c.via) for c in save.http_calls] == [
        ("PUT", "/api/items/{id}", "fetch"),
        ("POST", "/api/items", "axios"),
        ("GET", "/items/{id}", "client"),
    ]
    assert pf.symbol("usersApi").kind == "api_client"


def test_reexports_and_type_only_imports():
    pf = parse(
        """
        export { Button } from "./Button";
        export { default as Card } from "./Card";
        export * from "./forms";
        export type { Props } from "./types";
        import type { User } from "../api";
        import "./styles.css";
        """,
        "src/components/index.ts",
    )
    reexports = {r.spec: r.bindings for r in pf.imports if r.is_reexport}
    assert reexports == {
        "./Button": {"Button": "Button"},
        "./Card": {"Card": "default"},
        "./forms": {"*": "*"},
        "./types": {"Props": "Props"},
    }
    imports = [r for r in pf.imports if not r.is_reexport]
    assert [r.spec for r in imports] == ["../api"]  # CSS import ignored
    assert imports[0].type_only


def test_class_component():
    pf = parse("export class Old extends React.Component { render() { return null; } }")
    assert pf.symbol("Old").kind == "component"
