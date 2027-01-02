#!/usr/bin/env python3
"""The gate a change of Edward's passes before it may go live.

    self_gate.py --worktree CLONE --base SHA --report OUT.json

Always the running checkout's copy, never the one under test. It runs the backend suite on the test cluster (:5433),
and, when the change touches ``frontend/``, its types, tests and lint; changed shell scripts must parse, and run their
``scripts/test_<name>.sh`` when there is one. A backend test that fails is run again alone, then on the base: only one
that fails on the change and not on the base counts. No model is called and nothing costs money, so it says nothing
about how he judges things: ``scripts/judgement_eval.py`` is for that, by hand.

The report's ``result`` is ``pass``, ``fail``, or ``unavailable`` with ``missing``: what this Mac lacks to run it.
Exit 0, 1, 2. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LIVE = Path(os.environ.get("AGENTS_GATE_LIVE") or Path(__file__).resolve().parents[1])
DEPS = ("backend/requirements.txt", "backend/constraints.txt")
# The code under test gets no key, token or database of the running Edward.
KEEP = re.compile(r"^(HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_.*|PATH|HOMEBREW_PREFIX|EDWARD_TEST_.*|EDWARD_PG_BIN|TEST_PG_.*|"
                  r"SSL_CERT_FILE|NODE_EXTRA_CA_CERTS|PIP_.*|npm_config_.*|https?_proxy|HTTPS?_PROXY|no_proxy|NO_PROXY)$")


class Gate:
    def __init__(self, worktree: Path, base: str, report: Path) -> None:
        self.wt, self.base, self.report = worktree, base, report
        self.stages: List[Dict[str, Any]] = []
        self.missing: List[str] = []
        self.log = report.with_suffix(".log")
        self.env = {k: v for k, v in os.environ.items() if KEEP.match(k)}
        r = subprocess.run(["bash", "-c", '. "$1" && edward_service_path', "_", str(LIVE / "scripts/lib/edward-env.sh")],
                           capture_output=True, text=True, env=self.env)
        if r.returncode == 0 and r.stdout.strip():
            self.env["PATH"] = r.stdout.strip()

    def run(self, *argv: str, cwd: Optional[Path] = None, timeout: float = 3600, env: Optional[Dict[str, str]] = None
            ) -> Tuple[int, str]:
        with open(self.log, "a", encoding="utf-8") as out:
            out.write(f"\n{time.strftime('%F %T')} $ {' '.join(argv)[:600]}\n")
            try:
                r = subprocess.run(list(argv), cwd=str(cwd or self.wt), env={**self.env, **(env or {})}, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=timeout)
                code, text = r.returncode, r.stdout or ""
            except subprocess.TimeoutExpired:
                code, text = 124, f"no end after {timeout:g} s"
            except OSError as exc:
                code, text = 127, str(exc)
            out.write(text)
        return code, text

    def git(self, *args: str, cwd: Optional[Path] = None) -> str:
        return self.run("git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args, cwd=cwd)[1].strip()

    def stage(self, name: str, ok: bool, said: str = "", **more: Any) -> None:
        self.stages.append({"name": name, "ok": ok, "said": said[-1500:], **more})

    # ------------------------------------------------------------ the parts --

    def preflight(self, files: List[str]) -> None:
        if not (LIVE / "backend/.venv/bin/python").exists():
            self.missing.append(f"the backend's Python environment ({LIVE}/backend/.venv): run ./setup.sh")
        if self.run("bash", str(LIVE / "scripts/test-pg-cluster.sh"), "ensure")[0]:
            self.missing.append("the test database on :5433: run ./setup.sh")
        if any(f.startswith("frontend/") for f in files):
            if not shutil.which("npm", path=self.env["PATH"]):
                self.missing.append("Node (npm): brew install node")

    def python(self, files: List[str]) -> Optional[str]:
        """The running venv, or one of the clone's own when the change touches what is installed."""
        live = LIVE / "backend/.venv/bin/python"
        if not any(f in DEPS for f in files):
            return str(live)
        venv = self.wt / "backend/.venv"
        code, text = self.run(str(live), "-m", "venv", str(venv))
        if not code:
            code, text = self.run(str(venv / "bin/python"), "-m", "pip", "install", "-q", "-r", "requirements.txt", "-c",
                                  "constraints.txt", cwd=self.wt / "backend")
        self.stage("install", not code, text)
        return None if code else str(venv / "bin/python")

    def suite(self, python: str, tree: Path, tests: List[str]) -> Tuple[int, List[str], str]:
        """pytest there: its exit code, the ids that failed, the end of what it printed."""
        with tempfile.TemporaryDirectory() as cache:
            code, text = self.run("bash", str(LIVE / "scripts/with-test-db-lock.sh"), python, "-m", "pytest", *tests, "-q",
                                  "-o", f"cache_dir={cache}", cwd=tree / "backend", timeout=3 * 3600,
                                  env={"TEST_DATABASE_URL": "postgresql+asyncpg://edward:edward@localhost:5433/"
                                                            "evolve_gate_test"})
            try:
                failed = sorted(json.loads((Path(cache) / "v/cache/lastfailed").read_text()))
            except (OSError, ValueError):
                failed = []
        return code, failed, text.strip()[-1500:]

    def backend(self, files: List[str]) -> None:
        python = self.python(files)
        if python is None:
            return
        code, failed, said = self.suite(python, self.wt, ["tests"])
        if code == 0 or (code == 1 and not failed):
            return self.stage("backend tests", code == 0, said)
        if not failed or len(failed) > 200:
            return self.stage("backend tests", False, said, failed=failed[:50])
        code, again, said = self.suite(python, self.wt, failed)
        if code not in (0, 1):
            return self.stage("backend tests", False, said, failed=failed[:50])
        before: List[str] = []
        if again:
            tree = Path(tempfile.mkdtemp(prefix="edward-gate-base-"))
            try:
                self.git("worktree", "add", "--detach", "--force", str(tree / "base"), self.base)
                there = [t for t in again if (tree / "base/backend" / t.split("::")[0]).exists()]
                if there:
                    before = self.suite(str(LIVE / "backend/.venv/bin/python"), tree / "base", there)[1]
            finally:
                self.git("worktree", "remove", "--force", str(tree / "base"))
                shutil.rmtree(tree, ignore_errors=True)
        new = [t for t in again if t not in before]
        self.stage("backend tests", not new, said, failed=new[:50], failed_before_too=before[:50])

    def frontend(self) -> None:
        front = self.wt / "frontend"
        for name, argv in (("npm ci", ("npm", "ci", "--no-audit", "--no-fund")), ("types", ("npx", "tsc", "--noEmit", "-p", ".")),
                           ("frontend tests", ("npm", "test")), ("lint", ("npm", "run", "lint"))):
            code, text = self.run(*argv, cwd=front)
            self.stage(name, not code, text)
            if code and name == "npm ci":
                return

    def scripts(self, files: List[str]) -> None:
        bad = []
        for f in files:
            if not f.endswith(".sh") or not (self.wt / f).exists():
                continue
            own = self.wt / "scripts" / f"test_{Path(f).stem.replace('-', '_')}.sh"
            if self.run("bash", "-n", f)[0] or (own.exists() and self.run("bash", str(own), timeout=900)[0]):
                bad.append(f)
        self.stage("shell scripts", not bad, f"these do not pass: {', '.join(bad)}" if bad else "", failed=bad)

    def go(self) -> int:
        files = self.git("diff", "--name-only", f"{self.base}...HEAD").splitlines()
        head = self.git("rev-parse", "HEAD")
        self.preflight(files)
        if not self.missing:
            self.backend(files)
            if any(f.startswith("frontend/") for f in files):
                self.frontend()
            if any(f.endswith(".sh") for f in files):
                self.scripts(files)
            if self.git("status", "--porcelain", "--untracked-files=no") or self.git("rev-parse", "HEAD") != head:
                self.stage("the clone", False, "running the tests changed the code under test")
        failed = [s["name"] for s in self.stages if not s["ok"]]
        result = "unavailable" if self.missing else "fail" if failed else "pass"
        self.report.write_text(json.dumps({"result": result, "head": head, "base": self.base, "stages": self.stages, "failed": failed,
                                           "missing": self.missing, "log": str(self.log)}, indent=1), encoding="utf-8")
        print(f"{result}: {', '.join(self.missing or failed) or 'everything ran and passed'} ({self.report})")
        return {"pass": 0, "fail": 1, "unavailable": 2}[result]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--worktree", required=True, type=Path)
    p.add_argument("--base", required=True)
    p.add_argument("--report", required=True, type=Path)
    a = p.parse_args()
    a.report.parent.mkdir(parents=True, exist_ok=True)
    return Gate(a.worktree.resolve(), a.base, a.report.resolve()).go()


if __name__ == "__main__":
    sys.exit(main())
