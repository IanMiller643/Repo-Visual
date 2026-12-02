"""AI explanations: send one finding + the relevant code to Claude and stream the answer.

The rules engine already decided *that* something is a problem; the model only
explains it and proposes a refactor.
"""

import json
from collections.abc import AsyncIterator

import anthropic
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AnalysisJob, Finding, GraphNode, SourceFile
from app.services.secrets import redact_secrets

MAX_FILES = 6
MAX_CHARS_PER_FILE = 30_000

SYSTEM_PROMPT = """You are a senior engineer reviewing the *structure* of a React + FastAPI + \
PostgreSQL codebase for readability and scalability.

A deterministic rules engine has already detected one structural issue. Your job:
1. Explain in plain language what the issue is in this specific code and why it matters \
(2-4 short paragraphs, no jargon without a definition). Refer to real file and function names.
2. Describe the refactor you recommend as a short numbered list of steps.
3. Show the refactored version of the single most important file.

Format rules:
- Write Markdown.
- For step 3, output exactly one fenced code block whose info string is \
`refactor:<path of the file being rewritten>` (for example ```refactor:src/pages/Users.tsx), \
containing the COMPLETE new content of that file. If the refactor also needs a new file, describe \
it in the steps and show it in an ordinary fenced block before the refactor block.
- Don't invent problems beyond the one reported. If the finding looks like a false positive, \
say so plainly and skip the refactor block.
- Some values in the code may read [REDACTED]; those were secrets removed before sending. Keep \
them as-is."""


def _excerpt(content: str) -> str:
    if len(content) <= MAX_CHARS_PER_FILE:
        return content
    return content[:MAX_CHARS_PER_FILE] + "\n... [file truncated for length]"


def build_prompt(session: Session, job: AnalysisJob, finding: Finding) -> tuple[str, list[str]]:
    """Returns (user prompt, secret kinds redacted)."""
    nodes = {
        n.node_id: n
        for n in session.scalars(
            select(GraphNode).where(
                GraphNode.job_id == job.id, GraphNode.node_id.in_(finding.node_ids)
            )
        )
    }
    paths: list[str] = []
    for node_id in finding.node_ids:
        node = nodes.get(node_id)
        if node and node.path and node.path not in paths:
            paths.append(node.path)
    paths = paths[:MAX_FILES]

    files = {
        f.path: f.content
        for f in session.scalars(
            select(SourceFile).where(SourceFile.job_id == job.id, SourceFile.path.in_(paths))
        )
    }
    redacted_kinds: list[str] = []
    parts = [
        f"Repository: {job.repo_url}",
        "",
        "## Finding",
        f"Rule: {finding.rule_id} (severity: {finding.severity})",
        f"Title: {finding.title}",
        f"Details: {finding.message}",
        f"Extra data: {json.dumps(finding.meta)[:2000]}",
        "",
        "## Relevant files",
    ]
    for path in paths:
        if path not in files:
            continue
        clean, kinds = redact_secrets(_excerpt(files[path]))
        redacted_kinds += kinds
        parts += [f"### {path}", "```", clean, "```", ""]
    return "\n".join(parts), redacted_kinds


async def stream_explanation(prompt: str) -> AsyncIterator[dict]:
    """Yields {"event": ..., "data": ...} dicts ready for an SSE response."""
    if not settings.anthropic_api_key:
        yield {
            "event": "error",
            "data": "AI explanations are not configured. Set ANTHROPIC_API_KEY in backend/.env.",
        }
        return
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    try:
        async with client.beta.messages.stream(
            model=settings.anthropic_model,
            max_tokens=64000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            async for text in stream.text_stream:
                yield {"event": "delta", "data": json.dumps(text)}
            final = await stream.get_final_message()
        if final.stop_reason == "refusal":
            yield {"event": "error", "data": "The model declined to answer this request."}
        elif final.stop_reason == "max_tokens":
            yield {"event": "error", "data": "The answer was cut off (too long)."}
        yield {"event": "done", "data": final.stop_reason or ""}
    except anthropic.AuthenticationError:
        yield {"event": "error", "data": "The Anthropic API key was rejected."}
    except anthropic.RateLimitError:
        yield {"event": "error", "data": "Rate limited by the AI provider; try again shortly."}
    except anthropic.APIStatusError as exc:
        yield {"event": "error", "data": f"AI provider error ({exc.status_code})."}
    except anthropic.APIConnectionError:
        yield {"event": "error", "data": "Could not reach the AI provider."}
