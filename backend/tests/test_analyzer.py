"""End-to-end analysis of tests/fixtures/fullstack (no network, no database)."""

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
