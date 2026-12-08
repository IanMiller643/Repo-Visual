"""End-to-end analysis of tests/fixtures/fullstack (no network, no database)."""

from textwrap import dedent

from app.analysis.analyzer import analyze_directory
from app.analysis.graph import best_route_match, normalize_url, split_path
from app.analysis.rules import feature_of

USERS = "sym:backend/app/api/routes/users.py#"
FRONT = "sym:frontend/src/"


def edges(result, type_):
    return {(u, v) for u, v, d in result.graph.edges(data=True) if d["type"] == type_}


def test_route_paths_follow_include_router_prefixes(fullstack_result):
    g = fullstack_result.graph
    assert g.nodes[USERS + "read_users"]["meta"]["path"] == "/api/v1/users"
    assert g.nodes[USERS + "read_user"]["label"] == "GET /api/v1/users/{user_id}"
    assert g.nodes[USERS + "read_user"]["meta"]["mounted"] is True


def test_schema_inheritance_is_detected(fullstack_result):
    g = fullstack_result.graph
    assert g.nodes["sym:backend/app/schemas.py#UserCreate"]["type"] == "schema"


def test_frontend_edges(fullstack_result):
    renders = edges(fullstack_result, "renders")
    assert (f"{FRONT}App.tsx#App", f"{FRONT}pages/UsersPage.tsx#UsersPage") in renders
    assert ("file:frontend/src/main.tsx", f"{FRONT}App.tsx#App") in renders
    calls = edges(fullstack_result, "calls")
    assert (f"{FRONT}hooks/useUsers.ts#useUsers", f"{FRONT}api/users.ts#listUsers") in calls


def test_barrel_imports_point_at_real_files(fullstack_result):
    imports = edges(fullstack_result, "imports")
    assert ("file:frontend/src/App.tsx", "file:frontend/src/pages/ItemsPage.tsx") in imports
    assert ("file:frontend/src/App.tsx", "file:frontend/src/pages/index.ts") not in imports


def test_backend_edges(fullstack_result):
    calls = edges(fullstack_result, "calls")
    assert (USERS + "create_user", "sym:backend/app/crud.py#create_user") in calls
    assert ("sym:backend/app/crud.py#create_user", "table:user") in edges(
        fullstack_result, "writes_table"
    )
    assert (USERS + "read_users", "table:user") in edges(fullstack_result, "reads_table")
    assert (USERS + "read_users", "sym:backend/app/schemas.py#UserPublic") in edges(
        fullstack_result, "uses_schema"
    )


def test_http_requests_match_routes(fullstack_result):
    g = fullstack_result.graph
    http = {(u, v): d for u, v, d in g.edges(data=True) if d["type"] == "http_request"}
    exact = http[
        (f"{FRONT}pages/ItemsPage.tsx#ItemsPage", "sym:backend/app/api/routes/items.py#list_items")
    ]
    assert exact["confidence"] == "confirmed"
    via_base_url = http[(f"{FRONT}api/users.ts#listUsers", USERS + "read_users")]
    assert via_base_url["confidence"] == "inferred"  # axios baseURL hides the /api/v1 prefix


def test_unresolved_imports_are_kept(fullstack_result):
    assert ("file:frontend/src/components/Broken.tsx", "unresolved:./DoesNotExist") in edges(
        fullstack_result, "imports"
    )
    assert fullstack_result.summary["unresolved_imports"] == 1


def test_every_rule_fires_once(fullstack_result):
    by_rule = {}
    for f in fullstack_result.findings:
        by_rule.setdefault(f.rule_id, []).append(f)
    assert {k: len(v) for k, v in by_rule.items()} == {
        "circular-import": 1,
        "route-direct-db": 1,
        "component-direct-fetch": 1,
        "single-feature-util": 1,
        "scattered-feature": 1,
    }
    cycle = by_rule["circular-import"][0]
    assert set(cycle.node_ids) == {
        "file:backend/app/core/alpha.py",
        "file:backend/app/core/beta.py",
    }
    assert by_rule["route-direct-db"][0].node_ids[0] == USERS + "read_users"
    assert "user" in by_rule["scattered-feature"][0].title


def test_every_edge_has_confidence(fullstack_result):
    for _, _, d in fullstack_result.graph.edges(data=True):
        assert d["confidence"] in {"confirmed", "inferred"}


def test_feature_of():
    assert feature_of("frontend/src/components/users/UserCard.tsx") == ("user", "components")
    assert feature_of("frontend/src/hooks/useUsers.ts") == ("user", "hooks")
    assert feature_of("backend/app/api/routes/items.py") == ("item", "routes")
    assert feature_of("frontend/src/main.tsx") == (None, None)


def test_url_normalisation_and_matching():
    assert normalize_url("https://x.dev/api/users/?q=1") == "/api/users"
    assert normalize_url("{API_URL}/users/{id}") == "/users/{id}"
    assert normalize_url("relative/path") is None
    routes = [
        ("r1", {"meta": {"methods": ["GET"]}}, split_path("/users/{id}")),
        ("r2", {"meta": {"methods": ["GET"]}}, split_path("/users/me")),
    ]
    assert best_route_match("/users/me", "GET", routes) == ("r2", "confirmed")
    assert best_route_match("/users/{userId}", "GET", routes) == ("r1", "confirmed")
    assert best_route_match("/users/me", "POST", routes) is None
    # a tie on fixed segments goes to the route whose fixed segments all match
    assert best_route_match("/users/{userId}", "GET", routes[::-1]) == ("r1", "confirmed")


def test_generated_client_settings_prefix_and_table_references(tmp_path):
    """A generated OpenAPI service class, a router mounted at settings.API_V1_STR, and two
    SQLModel tables whose columns are partly inherited."""
    files = {
        "backend/app/core/config.py": """
            class Settings:
                API_V1_STR: str = "/api/v1"
            settings = Settings()
        """,
        "backend/app/models.py": """
            from sqlmodel import Field, Relationship, SQLModel
            class UserBase(SQLModel):
                email: str
            class User(UserBase, table=True):
                id: int = Field(primary_key=True)
                items: list["Item"] = Relationship(back_populates="owner")
            class Item(SQLModel, table=True):
                id: int = Field(primary_key=True)
                owner_id: int = Field(foreign_key="user.id")
                owner: User | None = Relationship(back_populates="items")
        """,
        "backend/app/main.py": """
            from fastapi import APIRouter, FastAPI
            from app.core.config import settings
            router = APIRouter(prefix="/users")
            @router.get("/{user_id}")
            def read_user(user_id: int): ...
            @router.get("/me")
            def read_me(): ...
            app = FastAPI()
            app.include_router(router, prefix=settings.API_V1_STR)
        """,
        "frontend/src/client/sdk.gen.ts": """
            import { client } from "./client.gen";
            export class UsersService {
                static readUser(options: O) {
                    return (options.client ?? client).get({ url: "/api/v1/users/{user_id}", ...options });
                }
            }
        """,
        "frontend/src/client/client.gen.ts": "export const client = createClient();",
        "frontend/src/client/index.ts": 'export * from "./sdk.gen";',
        "frontend/src/Profile.tsx": """
            import { UsersService } from "./client";
            export function Profile() { UsersService.readUser({}); return <div />; }
        """,
    }
    for path, source in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(dedent(source))
    result = analyze_directory(tmp_path, "mini")
    g = result.graph

    method = "sym:frontend/src/client/sdk.gen.ts#UsersService.readUser"
    route = "sym:backend/app/main.py#read_user"
    assert g.nodes[route]["label"] == "GET /api/v1/users/{user_id}"
    assert ("sym:frontend/src/Profile.tsx#Profile", method) in edges(result, "calls")
    assert g.edges[method, route, "http_request"]["confidence"] == "confirmed"

    user = g.nodes["table:user"]["meta"]
    assert [c["name"] for c in user["columns"]] == ["email", "id"]  # inherited first
    assert [r["name"] for r in user["relationships"]] == ["items"]
    ref = g.edges["table:item", "table:user", "references"]
    assert ref["confidence"] == "confirmed"
    assert ref["meta"]["via"] == ["owner_id → user.id"]
