"""API tests. Cloning is replaced by the local fixture repo, so no network is needed."""

import shutil
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.analysis.clone import CloneError
from app.main import app
from app.services import jobs
from tests.conftest import FIXTURES


@pytest.fixture()
def client(db, monkeypatch, tmp_path):
    @contextmanager
    def fake_clone(url, owner, repo):
        dest = tmp_path / "repo"
        shutil.copytree(FIXTURES / "fullstack", dest)
        yield dest, "abc123"

    monkeypatch.setattr(jobs, "cloned_repo", fake_clone)
    with TestClient(app) as c:
        yield c


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("url", ["https://gitlab.com/a/b", "not a url", "https://github.com/a"])
def test_rejects_non_github_urls(client, url):
    assert client.post("/analyses", json={"repo_url": url}).status_code == 422


def test_full_analysis_flow(client):
    # TestClient runs background tasks before returning, so the job is done afterwards.
    resp = client.post("/analyses", json={"repo_url": "github.com/acme/shop.git"})
    assert resp.status_code == 202
    job = resp.json()
    assert job["repo_url"] == "https://github.com/acme/shop"

    job = client.get(f"/analyses/{job['id']}").json()
    assert job["status"] == "completed", job["error"]
    assert job["commit_sha"] == "abc123"
    assert job["summary"]["files"] == 25

    graph = client.get(f"/analyses/{job['id']}/graph").json()
    node_ids = {n["id"] for n in graph["nodes"]}
    assert "sym:backend/app/api/routes/users.py#read_users" in node_ids
    assert any(e["type"] == "http_request" for e in graph["edges"])

    findings = client.get(f"/analyses/{job['id']}/findings").json()
    assert len(findings) == 5

    source = client.get(
        f"/analyses/{job['id']}/files", params={"path": "backend/app/crud.py"}
    ).json()
    assert "def create_user" in source["content"]

    events = client.get(f"/analyses/{job['id']}/events").text
    assert "event: progress" in events and '"completed"' in events

    listed = client.get("/analyses").json()
    assert listed[0]["id"] == job["id"]


def test_clone_errors_mark_job_failed(client, monkeypatch):
    @contextmanager
    def failing_clone(url, owner, repo):
        raise CloneError("Repository is too big")
        yield  # pragma: no cover

    monkeypatch.setattr(jobs, "cloned_repo", failing_clone)
    job = client.post("/analyses", json={"repo_url": "https://github.com/a/b"}).json()
    job = client.get(f"/analyses/{job['id']}").json()
    assert job["status"] == "failed"
    assert job["error"] == "Repository is too big"


def test_explain_without_api_key(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "anthropic_api_key", None)
    job = client.post("/analyses", json={"repo_url": "https://github.com/a/b"}).json()
    finding = client.get(f"/analyses/{job['id']}/findings").json()[0]
    text = client.get(f"/analyses/{job['id']}/findings/{finding['id']}/explain").text
    assert "event: error" in text and "not configured" in text


def test_unknown_job_is_404(client):
    assert client.get("/analyses/nope").status_code == 404
    assert client.get("/analyses/nope/graph").status_code == 404
