#!/usr/bin/env python3
"""Put one tested change of Edward's live in this checkout, or go back by itself.

    self_rollout.py apply SPEC.json      restore point, merge, build, restart, watch (``agents ship`` runs it)
    self_rollout.py finish               go back if a rollout died half way (the watchdog, every 5 min)
    self_rollout.py back backend|frontend --why W   take back a change that went live in the last 24 h (the watchdog)

It runs from a copy in ``~/.edward-computer/rollout``, which Edward's sandboxed shell cannot write: the checkout's own
copy is among the files a change may replace. Its state is there too, one JSON file kept after every step, so whoever
comes next knows where it stopped. A held lock says a rollout is alive; a reboot drops it.

Exit codes: 0 live, or nothing to do; 3 a rollout is running; 4 refused, nothing changed; 10 went back; 11 needs a person.
The database is not put back: a change may only add to it (the version before must run on what it leaves), and a copy
was made first when the schema file changed. Standard library only.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LIVE, ALIVE, REFUSED, BACK, HUMAN = 0, 3, 4, 10, 11
RECENT_S = 24 * 3600
SCHEMA = "backend/services/database.py"
AS_EDWARD = ("-c", "user.name=Edward", "-c", "user.email=edward@localhost", "-c", "commit.gpgsign=false")


def env_s(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


def home() -> Path:
    raw = os.environ.get("EDWARD_COMPUTER_DIR")
    return (Path(raw).expanduser() if raw else Path.home() / ".edward-computer") / "rollout"


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Lock:
    """One rollout at a time. The fd is closed on exec, so a restarted backend never holds it."""

    def __init__(self) -> None:
        home().mkdir(parents=True, exist_ok=True)
        self.file = open(home() / "rollout.lock", "a+")

    def take(self) -> bool:
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False


def load() -> Dict[str, Any]:
    try:
        data = json.loads((home() / "current.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(state: Dict[str, Any], **changes: Any) -> None:
    state.update(changes, at=now())
    path = home() / "current.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def say(text: str) -> None:
    print(f"{now()} {text}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- commands --

class Site:
    """The live checkout, and the programs that build and restart it."""

    def __init__(self, live: str) -> None:
        self.live = Path(live)
        self.front = self.live / "frontend"
        self.env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL" and not k.startswith("PG")}
        lib = self.live / "scripts" / "lib" / "edward-env.sh"
        r = subprocess.run(["bash", "-c", '. "$1" && edward_service_path', "_", str(lib)], capture_output=True, text=True,
                           env=self.env)
        if r.returncode == 0 and r.stdout.strip():
            self.env["PATH"] = r.stdout.strip()

    def run(self, *argv: str, cwd: Optional[Path] = None, timeout: float = 1800) -> Tuple[int, str]:
        say("$ " + " ".join(argv))
        try:
            r = subprocess.run(list(argv), cwd=str(cwd or self.live), env=self.env, capture_output=True, text=True,
                               timeout=timeout, stdin=subprocess.DEVNULL)
            code, text = r.returncode, (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            code, text = 124, f"no end after {timeout:g} s"
        except OSError as exc:
            code, text = 127, str(exc)
        if text.strip():
            say(text.strip()[-3000:])
        return code, text.strip()

    def git(self, *args: str) -> str:
        r = subprocess.run(["git", *args], cwd=str(self.live), env=self.env, capture_output=True, text=True, timeout=120)
        return r.stdout.strip() if r.returncode == 0 else ""

    def dirty(self) -> List[str]:
        return [ln.split(None, 1)[1] for ln in self.git("status", "--porcelain", "--untracked-files=no").splitlines()]

    def build_id(self) -> Optional[str]:
        try:
            return (self.front / ".next" / "BUILD_ID").read_text().strip() or None
        except OSError:
            return None

    def build_current(self) -> bool:
        """Would the frontend's next start serve the build it has (``ensure-build.sh``)?"""
        script = self.front / "ensure-build.sh"
        r = subprocess.run(["bash", "-c", 'ENSURE_BUILD_LIB_ONLY=1 . "$1"; needs_build "$2"', "_", str(script), str(self.front)],
                           capture_output=True, env=self.env)
        return r.returncode == 1


def touched(files: List[str]) -> List[str]:
    """Which of his two services a change needs restarted. Pure."""
    def runs(part: str, *tests: str) -> bool:
        return any(f.startswith(part + "/") and not f.endswith(".md") and not f.startswith(tests) for f in files)

    out = []
    if runs("backend", "backend/tests/"):
        out.append("backend")
    if runs("frontend", "frontend/__tests__/", "frontend/scripts/mock-api/"):
        out.append("frontend")
    return out


# ------------------------------------------------------------------ health --

def urls() -> Dict[str, str]:
    return {"backend": os.environ.get("EDWARD_ROLLOUT_BACKEND_URL") or "http://127.0.0.1:8000",
            "frontend": os.environ.get("EDWARD_ROLLOUT_FRONTEND_URL") or "http://127.0.0.1:3000"}


def get(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 10) -> Tuple[int, str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as r:
            return r.status, r.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (OSError, ValueError):
        return 0, ""


def up(service: str) -> bool:
    code, _ = get(urls()[service] + ("/health" if service == "backend" else "/login"))
    return code == 200 if service == "backend" else 0 < code < 500


def health_dir() -> Path:
    return Path(os.environ.get("EDWARD_HEALTH_STATE") or "~/.edward-health").expanduser()


def report_code() -> int:
    """The health report's answer, which walks most of the backend; 0 when there is no key to ask with."""
    try:
        token = (health_dir() / "audit.token").read_text().strip()
    except OSError:
        return 0
    return get(urls()["backend"] + "/api/health/report", {"Authorization": f"Bearer {token}"}, timeout=60)[0]


def scheduler_stamp() -> float:
    raw = os.environ.get("EDWARD_SCHEDULER_ALIVE_PATH")
    path = Path(raw).expanduser() if raw else health_dir() / "scheduler.alive"
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def watch(services: List[str], *, started: float, boot_s: float, watch_s: float, before: Dict[str, Any]) -> Optional[str]:
    """None when what was restarted came up and stayed up, else what went wrong."""
    poll, seen, bad = env_s("EDWARD_ROLLOUT_POLL_S", 5), False, 0
    while True:
        down = [s for s in services if not up(s)]
        if not down:
            seen, bad = True, 0
        else:
            bad += 1
            if seen and bad >= 3:
                return f"the {' and '.join(down)} came up, then stopped answering"
            if not seen and time.time() - started > boot_s:
                return f"the {' and '.join(down)} did not come up in {boot_s:g} s"
        if seen and not bad and time.time() - started >= watch_s:
            break
        time.sleep(poll)
    if "backend" in services:
        if before.get("scheduler") and scheduler_stamp() <= started:
            return "the scheduler has not polled since the restart"
        if before.get("report") == 200 and report_code() != 200:
            return "the health report stopped answering"
    return None


def wait_quiet(seconds: float) -> Optional[str]:
    """None at a moment nothing of his is running (no turn, wake, call or event), else what never ended."""
    deadline, busy = time.time() + seconds, "the backend did not say"
    while True:
        code, body = get(urls()["backend"] + "/api/release/quiescent")
        if code in (404, 403):  # a version without the question: nothing to wait for
            return None
        try:
            data = json.loads(body) if code == 200 else {}
        except ValueError:
            data = {}
        if data.get("quiescent"):
            return None
        busy = ", ".join(str(b) for b in data.get("busy") or []) or busy
        if time.time() >= deadline:
            return busy
        time.sleep(env_s("EDWARD_ROLLOUT_POLL_S", 5))


# ------------------------------------------------------------------- ending --

def finished(state: Dict[str, Any], result: str, why: str, code: int) -> int:
    save(state, phase="done", result=result, why=why[:2000], ended_at=now())
    folder = home() / "history"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{state['id']}.json").write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    say(f"{result}: {why}")
    if result != "refused" and state.get("outbox"):  # his journal, the wish and the check later: spool_service
        out = Path(state["outbox"])
        out.mkdir(parents=True, exist_ok=True)
        name = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        tmp = out / f".{name}.tmp"
        tmp.write_text(json.dumps({"cmd": "shipped", "v": 1, "id": state["id"]}), encoding="utf-8")
        os.replace(tmp, out / f"{name}.json")
    print(json.dumps({"result": result, "why": why, "merge": state.get("merge")}))
    return code


def own_merge(site: Site, state: Dict[str, Any]) -> Optional[str]:
    """The commit this rollout merged, also when it died before it wrote that down."""
    if state.get("merge"):
        return state["merge"]
    parents = site.git("rev-list", "--parents", "-n", "1", "HEAD").split()
    return parents[0] if parents[1:] == [state["base"], state["head"]] else None


def go_back(state: Dict[str, Any], why: str) -> int:
    """Put the checkout, the build and the services back to what ran before."""
    site = Site(state["live"])
    was = state.get("phase")
    save(state, phase="going_back", failed_in=state.get("failed_in") or was, why=why[:2000])
    say(f"going back: {why}")
    if (site.live / ".git" / "MERGE_HEAD").exists():
        site.run("git", "merge", "--abort")
    if (site.live / ".git" / "REVERT_HEAD").exists():
        site.run("git", "revert", "--abort")
    merge, head = own_merge(site, state), site.git("rev-parse", "HEAD")
    if merge and head == merge:
        code, text = site.run("git", "reset", "--keep", state["base"])
    elif merge and site.run("git", "merge-base", "--is-ancestor", merge, "HEAD")[0] == 0 and not state.get("taken_out"):
        code, text = site.run("git", *AS_EDWARD, "revert", "--no-edit", "-m", "1", merge)  # others' commits came after it
        if code:
            site.run("git", "revert", "--abort")
    else:
        code, text = 0, ""
    if code:
        return finished(state, "human", f"{why}. I could not take the change out of {site.live} by myself: {text[-300:]}", HUMAN)
    save(state, taken_out=True)
    services = list(state.get("services") or [])
    if "frontend" in services:
        for leftover in (".next-staging", ".next-staging.lock"):
            shutil.rmtree(site.front / leftover, ignore_errors=True)
        if state.get("lock_changed"):
            site.run("npm", "install", "--no-audit", "--no-fund", cwd=site.front)
        if state.get("build_before") and site.build_id() != state["build_before"]:
            site.run("bash", "frontend/rollback-build.sh")
        if state.get("build_was_current") and site.build_id() == state.get("build_before"):
            os.utime(site.front / ".next" / "BUILD_ID")  # the old build is the old code's again: no rebuild
    if not state.get("restarted") or not services:
        return finished(state, "rolled_back", why, BACK)
    started = time.time()
    for service in services:
        site.run("bash", "restart.sh", service)
    still = watch(services, started=started, boot_s=env_s("EDWARD_ROLLOUT_BOOT_S", 900), watch_s=0, before={})
    if still:
        return finished(state, "human", f"{why}. The version before is back in {site.live}, but {still}.", HUMAN)
    return finished(state, "rolled_back", why, BACK)


# -------------------------------------------------------------------- verbs --

def refusal(site: Site, s: Dict[str, Any]) -> Optional[str]:
    if not site.git("symbolic-ref", "--quiet", "--short", "HEAD"):
        return f"{site.live} is not on a branch (a detached HEAD): check one out first"
    dirty = site.dirty()
    if dirty:
        return f"{site.live} has uncommitted edits ({', '.join(dirty[:5])}): commit or undo them first"
    head = site.git("rev-parse", "HEAD")
    if head != s["base"]:
        return f"{site.live} moved on since the tests ran ({s['base'][:10]} then, {head[:10]} now): ship it again"
    down = [x for x in s["services"] if not up(x)]
    return f"the {' and '.join(down)} is not answering now: get that right first" if down else None


def apply(spec: Dict[str, Any]) -> int:
    site = Site(spec["live"])
    state = {**spec, "phase": "checking", "started_at": now(), "services": touched(spec["files"])}
    save(state)
    why = refusal(site, state)
    if why:
        return finished(state, "refused", why, REFUSED)
    if SCHEMA in state["files"]:
        code, text = site.run("bash", "backend/scripts/backup_memories.sh")
        if code:
            return finished(state, "refused", f"it changes the database and the copy before it failed: {text[-300:]}", REFUSED)
        state["database_copy"] = now()
    code, text = site.run("git", "fetch", "--quiet", "--no-tags", state["clone"], state["head"])
    if code:
        return finished(state, "refused", f"the change could not be fetched from {state['clone']}: {text[-300:]}", REFUSED)
    busy = wait_quiet(env_s("EDWARD_ROLLOUT_QUIET_S", 3600)) if state["services"] else None
    if busy:
        return finished(state, "refused", f"there was no quiet moment to restart in ({busy})", REFUSED)
    why = refusal(site, state)  # the wait may have been long
    if why:
        return finished(state, "refused", why, REFUSED)
    save(state, phase="merging", build_before=site.build_id(), build_was_current=site.build_current(),
         lock_changed="frontend/package-lock.json" in state["files"])
    before = {"scheduler": scheduler_stamp(), "report": report_code() if "backend" in state["services"] else 0}
    code, text = site.run("git", *AS_EDWARD, "merge", "--no-ff", "-m", state["message"], state["head"])
    if code:
        return go_back(state, f"the merge failed: {text[-300:]}")
    save(state, merge=site.git("rev-parse", "HEAD"))
    if site.git("rev-parse", "HEAD^{tree}") != site.git("rev-parse", state["head"] + "^{tree}"):
        return go_back(state, "what the merge made is not what was tested")
    if "frontend" in state["services"]:
        save(state, phase="building")
        if state["lock_changed"]:
            code, text = site.run("npm", "install", "--no-audit", "--no-fund", cwd=site.front)
        if not code:
            code, text = site.run("bash", "frontend/deploy-build.sh", timeout=3600)
        if code:
            return go_back(state, f"the frontend did not build: {text[-500:]}")
        wait_quiet(min(600, env_s("EDWARD_ROLLOUT_QUIET_S", 3600)))  # a turn begun meanwhile may end; then go on
    save(state, phase="restarting", restarted=bool(state["services"]))
    started = time.time()
    for service in state["services"]:
        code, text = site.run("bash", "restart.sh", service)
        if code:
            if code == 78:  # launchd serves another checkout: nothing was restarted
                save(state, restarted=False)
            return go_back(state, f"restart.sh {service} failed: {text[-300:]}")
    save(state, phase="watching")
    slow = any(f in ("backend/requirements.txt", "backend/constraints.txt") for f in state["files"])
    bad = watch(state["services"], started=started, boot_s=env_s("EDWARD_ROLLOUT_BOOT_S", 900 if slow else 300),
                watch_s=env_s("EDWARD_ROLLOUT_WATCH_S", 240), before=before)
    return go_back(state, bad) if bad else finished(state, "deployed", "it is live and answering", LIVE)


def back(service: str, why: str) -> int:
    state = load()
    if state.get("result") != "deployed" or service not in (state.get("services") or []):
        return LIVE
    try:
        import calendar

        age = time.time() - calendar.timegm(time.strptime(state["ended_at"], "%Y-%m-%dT%H:%M:%SZ"))
    except (KeyError, ValueError):
        return LIVE
    return go_back(state, why) if age < RECENT_S else LIVE


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("apply").add_argument("spec")
    sub.add_parser("finish")
    b = sub.add_parser("back")
    b.add_argument("service", choices=("backend", "frontend"))
    b.add_argument("--why", default="it broke after it went live")
    a = p.parse_args(argv)
    lock = Lock()
    if not lock.take():
        return ALIVE
    if a.cmd == "apply":
        return apply(json.loads(Path(a.spec).read_text(encoding="utf-8")))
    if a.cmd == "back":
        return back(a.service, a.why)
    state = load()
    if not state or state.get("phase") == "done":
        return LIVE
    return go_back(state, f"putting it live was interrupted while {state.get('phase')}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
