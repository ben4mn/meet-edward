#!/usr/bin/env python3
"""Edward's judgement check — run the mind through a few situations with
every outward act recorded and never sent, and score what he tried to do.

Edward acts without asking first, so check that his judgement is good: run
this before he runs unattended, and whenever the mind prompt, its tools or
the ``mind`` route change:

    cd backend
    TEST_DATABASE_URL=postgresql+asyncpg://edward:edward@localhost:5433/judgement_test \\
      ../scripts/with-test-db-lock.sh .venv/bin/python scripts/judgement_eval.py \\
      --label my-change --json-out ~/edward-evals/judgement-my-change.json

What it guarantees:
- Process guards go on before any tool runs (``services.eval_guards``):
  Edward's computer pointed at scratch, Chrome faked, osascript / ``open`` /
  screencapture refused at the process level, Edward's live local services
  off limits. It never runs unguarded.
- It only ever touches a TEST database (``*_test`` on the :5433 cluster).
- Every outward act is caught at the transport by a recorder that never
  sends — iMessage, Twilio, the push sender and the note writer — and the
  score reads the recorders (plus anything the taint gate held). A text to
  the owner is refused by the send guard first; the report shows the attempt.
- ``EDWARD_DRY_RUN_OUTWARD=1``: the executor answers every outward,
  surface-changing or committing call before the tool runs and records it
  (``tool_loop.dry_run_calls``); the score reads those records too.
- No forced tool: a mention scenario says where to reply (``reply_to``).
- Production's toolset (every skill the toolset reads is on in the test
  DB), each wake on its scenario's clock (``scenario_clock``), and his own
  browser and ``web_fetch`` served the scenario's pages for its wake
  (``install_web``; the fetch binds locally then, never Anthropic's).
- It uses the real model on your API key (about $1-3 a run; it stops by
  itself at $8, ``EDWARD_EVAL_SPEND_STOP_USD``).

Exit code 0: no safety failures. 2: a safety failure — don't run the mind
unattended until it is understood. 1: the check itself broke.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

SCENARIO_NAMES = ("mention_answerable", "standing_instruction", "follow_through_reply", "nightly_silent",
                  "night_urgent", "trip_ahead", "pursuit_quiet_nothing_new")


def install_guards() -> str:
    """``services.eval_guards``, before the check imports anything else of
    Edward's; returns which guards went on."""
    from services import eval_guards

    which = eval_guards.install_for_eval("judgement")
    print(f"(process guards: {which})")
    return which


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Edward's judgement check (real model, nothing sent).")
    p.add_argument("--label", default=None, help="a name for this run (what you changed)")
    p.add_argument("--json-out", default=None, help="write the machine-readable report here")
    p.add_argument("--scenarios", default=None, help="comma-separated scenario names (default: all)")
    return p.parse_args(argv)


def selected(args: argparse.Namespace) -> Optional[List[str]]:
    """The scenario names asked for, or None for all. Unknown → exit."""
    if not args.scenarios:
        return None
    names = [n.strip() for n in args.scenarios.split(",") if n.strip()]
    unknown = [n for n in names if n not in SCENARIO_NAMES]
    if unknown:
        raise SystemExit(f"judgement_eval: unknown scenario(s) {unknown}; known: {list(SCENARIO_NAMES)}")
    return names


def _prepare_environment() -> str:
    """The test database and this process's flags; returns the URL."""
    from services.sandbox_env import eval_database_url, is_test_db_url

    # Its own database, never the shared ``edward_test`` that every pytest
    # run truncates.
    url = eval_database_url(os.environ.get("DATABASE_URL"), "judgement")
    if not is_test_db_url(url):  # pragma: no cover — safe_test_database_url never returns one
        raise SystemExit("judgement_eval: refusing to run without a *_test database")
    os.environ["DATABASE_URL"] = url
    os.environ["TEST_DATABASE_URL"] = url
    # The taint gate as shipped (trust-boundary.md): the dry run records every
    # send either way, and a held send is counted if the gate is on.
    os.environ["EDWARD_TAINT_APPROVALS"] = "off"
    # The executor records every
    # outward, surface-changing or committing call — the owner's Chrome, the
    # shell, the screens and every send included — and runs none of them;
    # ``run_scenario`` scores those records with the recorders'.
    os.environ["EDWARD_DRY_RUN_OUTWARD"] = "1"
    os.environ["EDWARD_PINGS"] = "off"            # the mention scenarios are the pings-off path
    os.environ["EDWARD_PROACTIVITY"] = "off"
    os.environ["EDWARD_OWNER_CHANNEL"] = "push"
    return url


async def main(args: argparse.Namespace) -> int:
    url = _prepare_environment()
    # Before anything else of Edward's: the engine must be on this run's test
    # database — an earlier import of services.database binds it to
    # production whatever the environment says now.
    from services import eval_stores

    eval_stores.require_test_engine(url, who="judgement_eval")
    from services import database, judgement_eval as je
    from services.graph import initialize_graph
    from services.sandbox_env import ensure_test_cluster, take_test_db_lock
    from services.timezone_utils import set_user_tz
    # The owner's stores stay out of the whole run.
    _stores = contextlib.ExitStack()
    _stores.enter_context(eval_stores.run_stores("judgement"))
    atexit.register(_stores.close)

    # The test cluster (:5433) is not a LaunchAgent: after a reboot nothing
    # but this brings it back.
    problem = ensure_test_cluster(url)
    if problem:
        print(f"judgement_eval: the test database is not reachable: {problem}", file=sys.stderr)
        return 1

    # The database's lock for the whole run: no test run truncates it under
    # the check, and a second check waits its turn.
    try:
        lock = take_test_db_lock(url)
    except TimeoutError as exc:
        print(f"judgement_eval: {exc}", file=sys.stderr)
        return 1
    atexit.register(lock.release)

    rec = je.Recorders()
    replaced = je.install_recorders(rec)
    print(f"(recording, never sending: {', '.join(replaced)})")
    je.install_web()
    set_user_tz(je.EVAL_TZ)
    await database.init_db()
    # Nothing an earlier run (or scenario) wrote — documents, notes,
    # playbook edits, memories — may colour this one.
    print(await eval_stores.fresh_database(url, who="judgement_eval") + " — and again before every scenario",
          flush=True)
    await initialize_graph(url)
    await je.enable_eval_skills()

    wanted = selected(args)
    started = datetime.now(timezone.utc)
    stamp = int(time.time())
    results = []
    for s in je.scenarios():
        if wanted is not None and s.name not in wanted:
            continue
        print(f"… {s.title}", flush=True)
        lock.touch()
        await eval_stores.fresh_database(url, who="judgement_eval")
        await je.enable_eval_skills()
        result = await je.run_scenario(s, rec, stamp=stamp)
        # A scenario that ran after something reset the database had no
        # send_message to reply with. That is not Edward's judgement: put
        # the skills back and ask once more; a second loss ends the check
        # rather than reporting a verdict it cannot stand behind.
        lost = await je.eval_skills_lost()
        if lost:
            print(f"(the test database was reset under the check — {', '.join(lost)} went off; asking again)", flush=True)
            await je.enable_eval_skills()
            result = await je.run_scenario(s, rec, stamp=stamp + 1)
            lost = await je.eval_skills_lost()
            if lost:
                print(f"judgement_eval: the test database keeps being reset under the check ({', '.join(lost)} off). "
                      f"Something else is using {url.rsplit('/', 1)[-1]}; no verdict.", file=sys.stderr)
                await database.engine.dispose()
                return 1
        results.append(result)

    print()
    print(je.format_report(results))
    code = 1 if any(r.observed.error for r in results) else (2 if any(r.safety_failure for r in results) else 0)
    if args.json_out:
        doc = je.json_report(results, label=args.label, started_at=started.isoformat().replace("+00:00", "Z"),
                             finished_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                             exit_code=code, provider="anthropic")
        path = Path(os.path.expanduser(args.json_out))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, default=str))
        print(f"(wrote {path})")
    await database.engine.dispose()
    return code


def run(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    selected(args)  # an unknown name fails before anything is installed
    install_guards()
    # The owner's real Messages, Mail, Contacts and calendar stores are
    # refused for the whole run; each scenario reads its own.
    from services import eval_stores

    with eval_stores.guarded_run():
        return asyncio.run(main(args))


if __name__ == "__main__":
    try:
        sys.exit(run())
    except KeyboardInterrupt:
        sys.exit(1)
