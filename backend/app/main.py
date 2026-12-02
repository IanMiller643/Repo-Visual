"""FastAPI app: HTTP routes for creating analyses and reading their results."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.db import SessionLocal, get_session
from app.models import AnalysisJob, Finding, GraphEdge, GraphNode, SourceFile
from app.schemas.analysis import (
    AnalysisCreate,
    EdgeRead,
    FindingRead,
    GraphRead,
    JobRead,
    NodeRead,
    SourceFileRead,
)
from app.services import ai, jobs

app = FastAPI(
    title="Repo Visual",
    description="Maps the structure of React + FastAPI + PostgreSQL repositories.",
    version="0.1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

SessionDep = Annotated[Session, Depends(get_session)]
TERMINAL = {"completed", "failed"}


def _job_or_404(session: Session, job_id: str) -> AnalysisJob:
    job = jobs.get_job(session, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return job


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/analyses", response_model=JobRead, status_code=202)
def create_analysis(body: AnalysisCreate, background: BackgroundTasks, session: SessionDep):
    """Start analysing a GitHub repo. Returns immediately; work happens in the background."""
    job = jobs.create_job(session, body.repo_url)
    background.add_task(jobs.run_analysis, job.id)
    return job


@app.get("/analyses", response_model=list[JobRead])
def list_analyses(session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    return jobs.list_jobs(session, limit)


@app.get("/analyses/{job_id}", response_model=JobRead)
def get_analysis(job_id: str, session: SessionDep):
    return _job_or_404(session, job_id)


@app.get("/analyses/{job_id}/events")
async def analysis_events(job_id: str) -> EventSourceResponse:
    """Server-Sent Events: pushes the job's status whenever it changes, until it finishes."""

    def snapshot() -> dict | None:
        with SessionLocal() as session:
            job = session.get(AnalysisJob, job_id)
            return JobRead.model_validate(job).model_dump(mode="json") if job else None

    async def stream() -> AsyncIterator[dict]:
        last = None
        while True:
            data = await run_in_threadpool(snapshot)
            if data is None:
                yield {"event": "error", "data": json.dumps({"detail": "Analysis not found"})}
                return
            key = (data["status"], data["progress"], data["message"])
            if key != last:
                last = key
                yield {"event": "progress", "data": json.dumps(data)}
            if data["status"] in TERMINAL:
                return
            await asyncio.sleep(0.5)

    return EventSourceResponse(stream())


@app.get("/analyses/{job_id}/graph", response_model=GraphRead)
def get_graph(job_id: str, session: SessionDep):
    _job_or_404(session, job_id)
    nodes = session.scalars(select(GraphNode).where(GraphNode.job_id == job_id))
    edges = session.scalars(select(GraphEdge).where(GraphEdge.job_id == job_id))
    return GraphRead(
        nodes=[
            NodeRead(
                id=n.node_id,
                type=n.type,
                role=n.role,
                label=n.label,
                path=n.path,
                line=n.line,
                end_line=n.end_line,
                meta=n.meta or {},
            )
            for n in nodes
        ],
        edges=[
            EdgeRead(
                id=e.id,
                source=e.source,
                target=e.target,
                type=e.type,
                confidence=e.confidence,
                meta=e.meta or {},
            )
            for e in edges
        ],
    )


@app.get("/analyses/{job_id}/findings", response_model=list[FindingRead])
def get_findings(job_id: str, session: SessionDep):
    _job_or_404(session, job_id)
    return session.scalars(
        select(Finding).where(Finding.job_id == job_id).order_by(Finding.id)
    ).all()


@app.get("/analyses/{job_id}/files", response_model=SourceFileRead)
def get_file(job_id: str, path: str, session: SessionDep):
    _job_or_404(session, job_id)
    source = session.scalar(
        select(SourceFile).where(SourceFile.job_id == job_id, SourceFile.path == path)
    )
    if source is None:
        raise HTTPException(status_code=404, detail="File not stored for this analysis")
    return SourceFileRead(path=source.path, content=source.content)


@app.get("/analyses/{job_id}/findings/{finding_id}/explain")
async def explain_finding(job_id: str, finding_id: int) -> EventSourceResponse:
    """Streams an AI explanation + refactor suggestion for one finding (SSE)."""

    def load() -> tuple[str, list[str]]:
        with SessionLocal() as session:
            job = _job_or_404(session, job_id)
            finding = session.get(Finding, finding_id)
            if finding is None or finding.job_id != job_id:
                raise HTTPException(status_code=404, detail="Finding not found")
            return ai.build_prompt(session, job, finding)

    prompt, redacted = await run_in_threadpool(load)

    async def stream() -> AsyncIterator[dict]:
        if redacted:
            yield {"event": "redacted", "data": json.dumps(redacted)}
        async for event in ai.stream_explanation(prompt):
            yield event

    return EventSourceResponse(stream())
