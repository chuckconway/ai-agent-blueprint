"""Tests for scripts/promote_image.sh, which picks the image a release uses."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "promote_image.sh"
IMAGE = "registry.test/app"

# Stands in for docker: `inspect` succeeds for images listed in $IMAGES, and `create` is logged.
FAKE_DOCKER = """#!/bin/sh
if [ "$3" = inspect ]; then
  grep -qx "$4" "$IMAGES" || { echo "not found" >&2; exit 1; }
else echo "$@" >> "$CREATED"; fi
"""


class Repo:
    """A git repository with a dev and a main branch, and a fake image registry."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.images = root / "images"
        self.created = root / "created"
        self.images.touch()
        self.created.touch()
        (root / "bin").mkdir()
        (root / "bin" / "docker").write_text(FAKE_DOCKER)
        (root / "bin" / "docker").chmod(0o755)
        self.git("init", "-q", "-b", "main", "work")
        self.commit("app.py", "v1")
        self.git("checkout", "-q", "-b", "dev")

    def git(self, *args: str) -> str:
        work = self.root / "work"
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        cwd = work if work.exists() else self.root
        command = ["git", *identity, "-c", "commit.gpgsign=false", *args]
        return subprocess.run(  # noqa: S603 - fixed git commands written in this file
            command, cwd=cwd, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, name: str, text: str, *, build: bool = False) -> str:
        (self.root / "work" / name).write_text(text)
        self.git("add", ".")
        self.git("commit", "-qm", text)
        sha = self.git("rev-parse", "HEAD")
        if build:
            with self.images.open("a") as images:
                images.write(f"{IMAGE}:dev-{sha}\n")
        return sha

    def release(self) -> None:
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "release", "dev")

    def promote(self) -> subprocess.CompletedProcess[str]:
        self.git("update-ref", "refs/remotes/origin/dev", "dev")
        env = os.environ | {
            "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
            "IMAGES": str(self.images),
            "CREATED": str(self.created),
        }
        return subprocess.run(  # noqa: S603 - runs this repo's own script
            ["bash", str(SCRIPT), IMAGE],  # noqa: S607 - bash from PATH, next to the fake docker
            cwd=self.root / "work",
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )


@pytest.fixture()
def repo(tmp_path: Path) -> Repo:
    """Provide a repository whose main branch has one commit and no image."""
    return Repo(tmp_path)


@pytest.mark.unit
def test_release_uses_the_image_built_from_its_code(repo: Repo) -> None:
    built = repo.commit("app.py", "v2", build=True)
    repo.release()

    assert repo.promote().returncode == 0
    created = repo.created.read_text()
    assert f"{IMAGE}:dev-{built}" in created
    assert f"--tag {IMAGE}:latest --tag {IMAGE}:{repo.git('rev-parse', 'HEAD')}" in created


@pytest.mark.unit
def test_release_ignores_a_newer_dev_image(repo: Repo) -> None:
    built = repo.commit("app.py", "v2", build=True)
    repo.release()
    repo.git("checkout", "-q", "dev")
    newer = repo.commit("app.py", "v3", build=True)
    repo.git("checkout", "-q", "main")

    assert repo.promote().returncode == 0
    assert f"dev-{built}" in repo.created.read_text()
    assert newer not in repo.created.read_text()


@pytest.mark.unit
def test_release_fails_when_its_code_has_no_image(repo: Repo) -> None:
    repo.commit("app.py", "v2", build=True)
    repo.commit("app.py", "v3")  # its dev build failed or is still running
    repo.release()

    result = repo.promote()

    assert result.returncode == 1
    assert "no dev image was built" in result.stderr
    assert "Last answer from the registry: not found" in result.stderr
    assert repo.created.read_text() == ""


@pytest.mark.unit
def test_docs_changes_reuse_the_image_before_them(repo: Repo) -> None:
    built = repo.commit("app.py", "v2", build=True)
    repo.commit("README.md", "docs don't start CI, so they get no image")
    repo.release()

    assert repo.promote().returncode == 0
    assert f"dev-{built}" in repo.created.read_text()
