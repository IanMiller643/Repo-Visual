"""Secret redaction, URL validation and clone clean-up."""

import os
import stat

import pytest

from app.analysis import clone
from app.analysis.clone import CloneError, enforce_limits, remove_tree
from app.schemas.analysis import parse_github_url
from app.services.secrets import redact_secrets


def test_redacts_known_token_formats():
    text = (
        'AWS = "AKIAABCDEFGHIJKLMNOP"\n'
        "gh = ghp_" + "a" * 36 + "\n"
        "DATABASE_URL = 'postgresql://app:s3cr3tpw@db:5432/app'\n"
        'API_KEY = "Zx81kQpL0vN3rT6yW2bM"\n'
        'PASSWORD = "changethis"\n'
    )
    out, kinds = redact_secrets(text)
    assert "AKIA" not in out and "ghp_" not in out and "s3cr3tpw" not in out
    assert "Zx81kQpL0vN3rT6yW2bM" not in out
    assert 'PASSWORD = "changethis"' in out  # obvious placeholder left alone
    assert "AWS access key" in kinds and "GitHub token" in kinds


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://github.com/fastapi/full-stack-fastapi-template",
            ("fastapi", "full-stack-fastapi-template"),
        ),
        ("github.com/a-b/c.d.git", ("a-b", "c.d")),
        ("https://www.github.com/a/b/", ("a", "b")),
    ],
)
def test_parse_github_url(url, expected):
    assert parse_github_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/a/../b",
        "file:///etc",
        "https://github.com/a/b/tree/main",
        "https://github.com/a/..",
    ],
)
def test_parse_github_url_rejects(url):
    with pytest.raises(ValueError):
        parse_github_url(url)


def test_remove_tree_handles_read_only_files(tmp_path):
    target = tmp_path / "clone" / ".git" / "objects"
    target.mkdir(parents=True)
    f = target / "pack"
    f.write_text("x")
    os.chmod(f, stat.S_IREAD)
    remove_tree(tmp_path / "clone")
    assert not (tmp_path / "clone").exists()


def test_enforce_limits(tmp_path, monkeypatch):
    for i in range(5):
        (tmp_path / f"f{i}.txt").write_text("hello")
    monkeypatch.setattr(clone.settings, "max_files", 3)
    with pytest.raises(CloneError, match="more than 3 files"):
        enforce_limits(tmp_path)
    monkeypatch.setattr(clone.settings, "max_files", 100)
    monkeypatch.setattr(clone.settings, "max_total_bytes", 10)
    with pytest.raises(CloneError, match="larger than"):
        enforce_limits(tmp_path)
