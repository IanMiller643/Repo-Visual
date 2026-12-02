"""Pydantic schemas: the shapes of JSON our API accepts and returns."""

import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

GITHUB_URL = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9_.-]{1,100}?)(?:\.git)?/?$"
)


def parse_github_url(url: str) -> tuple[str, str]:
    match = GITHUB_URL.match(url.strip())
    if not match or match["repo"] in {".", ".."}:
        raise ValueError("must look like https://github.com/<owner>/<repo>")
    return match["owner"], match["repo"]


class AnalysisCreate(BaseModel):
    repo_url: str = Field(examples=["https://github.com/fastapi/full-stack-fastapi-template"])

    @field_validator("repo_url")
    @classmethod
    def normalize(cls, value: str) -> str:
        owner, repo = parse_github_url(value)
        return f"https://github.com/{owner}/{repo}"


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    repo_url: str
    status: str
    progress: int
    message: str
    error: str | None
    commit_sha: str | None
    summary: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class NodeRead(BaseModel):
    id: str
    type: str
    role: str
    label: str
    path: str | None
    line: int | None
    end_line: int | None
    meta: dict[str, Any]


class EdgeRead(BaseModel):
    id: int
    source: str
    target: str
    type: str
    confidence: str
    meta: dict[str, Any]


class GraphRead(BaseModel):
    nodes: list[NodeRead]
    edges: list[EdgeRead]


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_id: str
    severity: str
    title: str
    message: str
    node_ids: list[str]
    meta: dict[str, Any]


class SourceFileRead(BaseModel):
    path: str
    content: str
