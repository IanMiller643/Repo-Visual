"""Safely clone an untrusted GitHub repo into a temporary directory.

Safety rules (the analyzed code is untrusted!):
- only https://github.com/<owner>/<repo> URLs (validated before we get here)
- shallow clone (--depth 1), no tags, no submodules, no LFS downloads
- git hooks disabled by pointing core.hooksPath at an empty directory
- no credential prompts; hard timeout
- size and file-count limits checked after cloning
- the clone is always deleted afterwards (see `cloned_repo`)
We never import, build, install or execute anything from the clone.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.config import settings


class CloneError(Exception):
    """Something went wrong that the user should see (bad repo, too big, ...)."""


def _force_remove(func, path, _exc) -> None:  # noqa: ANN001
    # git marks object files read-only; Windows refuses to delete those
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, onexc=_force_remove)


def check_remote_size(owner: str, repo: str) -> None:
    """Ask the GitHub API how big the repo is before downloading it. Best effort."""
    url = f"https://api.github.com/repos/{owner}/{repo}"
    req = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "repo-visual"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            info = json.load(resp)
    except Exception:  # rate limits, offline, private repo: fall back to post-clone checks
        return
    size_kb = info.get("size", 0)
    if size_kb > settings.max_repo_size_kb:
        raise CloneError(
            f"Repository is {size_kb // 1024} MB; the limit is "
            f"{settings.max_repo_size_kb // 1024} MB."
        )


def enforce_limits(root: Path) -> None:
    files = 0
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if ".git" in dirnames:
            dirnames.remove(".git")
        for name in filenames:
            files += 1
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_size
            except OSError:
                continue
        if files > settings.max_files:
            raise CloneError(f"Repository has more than {settings.max_files} files.")
        if total > settings.max_total_bytes:
            raise CloneError(
                f"Repository is larger than {settings.max_total_bytes // 1_000_000} MB."
            )


def git_clone(url: str, dest: Path) -> str:
    """Shallow-clone `url` into `dest`; returns the commit SHA."""
    empty_hooks = dest.parent / "no-hooks"
    empty_hooks.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LFS_SKIP_SMUDGE": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GCM_INTERACTIVE": "never",
    }
    cmd = [
        "git",
        "-c", f"core.hooksPath={empty_hooks}",
        "-c", "core.symlinks=false",
        "-c", "protocol.file.allow=never",
        "-c", "credential.helper=",
        "clone", "--depth", "1", "--single-branch", "--no-tags", "--no-recurse-submodules",
        "--quiet", "--", url, str(dest),
    ]  # fmt: skip
    try:
        subprocess.run(
            cmd,
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=settings.clone_timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        raise CloneError("Cloning took too long and was stopped.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()
        hint = detail[-1] if detail else "unknown error"
        raise CloneError(f"git clone failed: {hint}") from exc
    sha = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    ).stdout.strip()
    return sha


@contextmanager
def cloned_repo(url: str, owner: str, repo: str) -> Iterator[tuple[Path, str]]:
    """with cloned_repo(...) as (path, sha): ...  -- the clone is deleted afterwards."""
    check_remote_size(owner, repo)
    workdir = Path(tempfile.mkdtemp(prefix="repo-visual-"))
    try:
        dest = workdir / "repo"
        sha = git_clone(url, dest)
        enforce_limits(dest)
        yield dest, sha
    finally:
        remove_tree(workdir)
