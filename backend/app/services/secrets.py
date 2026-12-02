"""A small secret scanner: redact credentials from code before it leaves our server."""

import math
import re

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9_\-]{32,}\b")),
    ("Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("Stripe key", re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{20,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("connection string password", re.compile(r"(?<=://)[^:/\s@]+:[^@/\s]{3,}(?=@)")),
]  # fmt: skip

# key = "long random-looking value"
ASSIGNMENT = re.compile(
    r"""(?ix)
    (?P<name>[\w.-]*(?:secret|token|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key|credential)[\w.-]*)
    (?P<sep>\s*[:=]\s*)
    (?P<quote>["'`])(?P<value>[^"'`\n]{8,})(?P=quote)
    """
)


def _entropy(value: str) -> float:
    counts = {c: value.count(c) for c in set(value)}
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def redact_secrets(text: str) -> tuple[str, list[str]]:
    """Returns (redacted text, kinds of secrets found)."""
    found: list[str] = []
    for kind, pattern in PATTERNS:
        text, n = pattern.subn("[REDACTED]", text)
        found += [kind] * n

    def assignment(m: re.Match[str]) -> str:
        value = m["value"]
        placeholder = value.lower() in {"changethis", "changeme", "password", "secret"} or (
            value.startswith(("${", "{{", "<", "os.environ", "process.env"))
        )
        if placeholder or "[REDACTED]" in value or _entropy(value) < 3.0:
            return m.group(0)
        found.append(f"value of {m['name']}")
        return f"{m['name']}{m['sep']}{m['quote']}[REDACTED]{m['quote']}"

    text = ASSIGNMENT.sub(assignment, text)
    return text, found
