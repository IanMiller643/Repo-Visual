"""Creating analysis jobs, running them in the background, and saving their results."""

import logging
import traceback

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.analysis.analyzer import AnalysisResult, analyze_directory
from app.analysis.clone import CloneError, cloned_repo
from app.db import SessionLocal
from app.models import AnalysisJob, Finding, GraphEdge, GraphNode, SourceFile
from app.schemas.analysis import parse_github_url

log = logging.getLogger(__name__)

MAX_STORED_SOURCE_BYTES = 200_000  # per file


def create_job(session: Session, repo_url: str) -> AnalysisJob:
    job = AnalysisJob(repo_url=repo_url, status="queued", progress=0, message="Waiting to start")
    session.add(job)
    session.commit()
    return job


def _update(job_id: str, **fields) -> None:
    """Write progress in its own short transaction so the SSE stream sees it immediately."""
    with SessionLocal() as session:
        job = session.get(AnalysisJob, job_id)
        if job is None:
            return
        for key, value in fields.items():
            setattr(job, key, value)
        session.commit()


def save_result(session: Session, job_id: str, result: AnalysisResult) -> None:
    g = result.graph
    nodes = [
        {
            "job_id": job_id,
            "node_id": nid,
            "type": data["type"],
            "role": data["role"],
            "label": data["label"][:500],
            "path": data.get("path"),
            "line": data.get("line"),
            "end_line": data.get("end_line"),
            "meta": data.get("meta", {}),
        }
        for nid, data in g.nodes(data=True)
    ]
    edges = [
        {
            "job_id": job_id,
            "source": u,
            "target": v,
            "type": data["type"],
            "confidence": data["confidence"],
            "meta": data.get("meta", {}),
        }
        for u, v, data in g.edges(data=True)
    ]
    findings = [
        {
            "job_id": job_id,
            "rule_id": f.rule_id,
            "severity": f.severity,
            "title": f.title[:500],
            "message": f.message,
            "node_ids": f.node_ids,
            "meta": f.meta,
        }
        for f in result.findings
    ]
    sources = [
        {"job_id": job_id, "path": path, "content": text}
        for path, text in result.sources.items()
        if len(text.encode("utf-8", "replace")) <= MAX_STORED_SOURCE_BYTES
    ]
    for model, rows in (
        (GraphNode, nodes),
        (GraphEdge, edges),
        (Finding, findings),
        (SourceFile, sources),
    ):
        if rows:
            session.execute(insert(model), rows)


def run_analysis(job_id: str) -> None:
    """The background task. Never raises: failures are recorded on the job instead."""
    with SessionLocal() as session:
        job = session.get(AnalysisJob, job_id)
        if job is None:
            return
        repo_url = job.repo_url

    def progress(pct: int, message: str) -> None:
        _update(job_id, progress=pct, message=message)

    try:
        owner, repo = parse_github_url(repo_url)
        _update(job_id, status="cloning", progress=5, message="Cloning repository")
        with cloned_repo(repo_url + ".git", owner, repo) as (path, sha):
            _update(
                job_id,
                status="analyzing",
                commit_sha=sha,
                progress=15,
                message="Cloned; starting analysis",
            )
            result = analyze_directory(path, f"{owner}/{repo}", progress)
        _update(job_id, status="saving", progress=92, message="Saving results")
        with SessionLocal() as session:
            save_result(session, job_id, result)
            job = session.get(AnalysisJob, job_id)
            assert job is not None
            job.summary = result.summary
            job.status, job.progress, job.message = "completed", 100, "Done"
            session.commit()
    except CloneError as exc:
        _update(job_id, status="failed", error=str(exc), message="Failed")
    except Exception as exc:
        log.exception("analysis %s crashed", job_id)
        _update(
            job_id,
            status="failed",
            message="Failed",
            error=f"Internal error: {exc!r}\n{traceback.format_exc(limit=3)}",
        )


def get_job(session: Session, job_id: str) -> AnalysisJob | None:
    return session.get(AnalysisJob, job_id)


def list_jobs(session: Session, limit: int = 20) -> list[AnalysisJob]:
    stmt = select(AnalysisJob).order_by(AnalysisJob.created_at.desc()).limit(limit)
    return list(session.scalars(stmt))
