#!/usr/bin/env python3
"""Daily memory-health report, recorded for the health report.

Measures the memory store's 30-day health targets (docs/architecture/memory.md)
against the live database and the backend log. Runs from the
``<prefix>.memory-report`` LaunchAgent (``EDWARD_LAUNCHD_PREFIX``, default
``com.meet-edward``) at 09:05, after the deep health check; ``--push`` (the
name the LaunchAgent passes) writes one ``memory_report`` ledger row — the
verdict and the summary counts — that ``GET /api/health/report`` shows.
Nothing reaches the owner from here.

Targets (a miss flips the title to "needs a look"):
  memories/day  < 30          kept after the nightly tidy, averaged over 7 days
  entity ok     >= 80%        when at least 5 calls were made
  checkpoints   < 500 MB      the three langgraph tables
  disk          >= 10 GB free

No push: a push a day about the memory store's plumbing is noise. Whoever
runs a health check reads the row.

Usage:
    python scripts/memory_health_report.py            # print only
    python scripts/memory_health_report.py --push     # print and record the ledger row
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

LOG_PATH = Path(os.getenv("EDWARD_BACKEND_LOG", "/tmp/edward-backend.log"))

# What stays, not what a day writes down: a busy day writes 30–130 rows and the
# 03:00 tidy keeps about a third. At 15 written the report said "needs a look"
# every day.
TARGET_MEMORIES_PER_DAY = 30
TARGET_ENTITY_OK_RATE = 0.80
MIN_ENTITY_CALLS = 5
TARGET_CHECKPOINT_MB = 500
TARGET_DISK_FREE_GB = 10


# ── pure ──────────────────────────────────────────────────────────────


def assess(m: dict) -> dict:
    """Turn raw metrics into a verdict: ``status``, ``misses`` (what is off
    target, worst first) and ``lines`` (every figure, one per line)."""
    misses: list[str] = []
    lines: list[str] = []

    per_day = m["memories_kept_per_day"]
    by_src = ", ".join(f"{k} {v}" for k, v in sorted(m.get("memories_by_source", {}).items(), key=lambda kv: -kv[1]))
    line = (f"memories/day kept {per_day} (target <{TARGET_MEMORIES_PER_DAY}), written in the last 24 h "
            f"{m['memories_last_24h']}") + (f": {by_src}" if by_src else "")
    if per_day >= TARGET_MEMORIES_PER_DAY:
        misses.append(line)
    lines.append(line)

    ok, to = m["entity_ok"], m["entity_timeouts"]
    total = ok + to
    if total >= MIN_ENTITY_CALLS:
        rate = ok / total
        line = f"entity ok {ok}/{total} ({rate:.0%}, target ≥{TARGET_ENTITY_OK_RATE:.0%})"
        if rate < TARGET_ENTITY_OK_RATE:
            misses.append(line)
    else:
        line = f"entity ok {ok}/{total} (too few calls to judge)"
    lines.append(line)

    line = f"checkpoint tables {m['checkpoint_mb']} MB (target <{TARGET_CHECKPOINT_MB})"
    if m["checkpoint_mb"] >= TARGET_CHECKPOINT_MB:
        misses.append(line)
    lines.append(line)

    line = f"disk free {m['disk_free_gb']} GB (floor {TARGET_DISK_FREE_GB})"
    if m["disk_free_gb"] < TARGET_DISK_FREE_GB:
        misses.append(line)
    lines.append(line)

    lines.append(f"live {m['live']}, never used {m['unused_live']}")
    # shown (any final context, his own rows in his wakes included)
    # beside cited. Shown counts began with 's deploy.
    if "never_shown_live" in m:
        lines.append(f"never shown {m['never_shown_live']}, shown but never cited {m['shown_never_cited_live']}, "
                     f"cited per 100 shown {m['cited_per_100_shown']}")
        lines.append(f"his own records {m['own_live']} ({m['own_shown_live']} shown)")
    if m.get("aged_14_60"):
        share = m["aged_14_60_never_retrieved"] / m["aged_14_60"]
        lines.append(f"14–60 days old never retrieved {m['aged_14_60_never_retrieved']}/{m['aged_14_60']} "
                     f"({share:.0%})")

    return {"status": "needs a look" if misses else "on track", "misses": misses, "lines": lines}


def format_push(verdict: dict) -> tuple[str, str]:
    """Title carries the verdict; the body leads with what is off target,
    then the rest, and stays short enough for a lock screen."""
    title = f"Memory: {verdict['status']}"
    ordered = verdict["misses"] + [l for l in verdict["lines"] if l not in verdict["misses"]]
    body = "\n".join(ordered)
    if len(body) > 400:
        body = body[:397].rstrip() + "…"
    return title, body


SUMMARY_KEYS = ("memories_last_24h", "memories_kept_per_day", "live", "unused_live", "entity_ok", "entity_timeouts",
                "checkpoint_mb", "disk_free_gb", "never_shown_live", "shown_never_cited_live",
                "cited_per_100_shown", "own_live", "own_shown_live", "aged_14_60",
                "aged_14_60_never_retrieved")


def summary_counts(m: dict, verdict: dict) -> dict:
    """The ledger row's detail: the verdict, how many targets missed, and
    the raw counts (well under the ledger's 600-char detail cap)."""
    out = {"status": verdict["status"], "misses": len(verdict["misses"])}
    out.update({k: m[k] for k in SUMMARY_KEYS if k in m})
    return out


# ── collection ────────────────────────────────────────────────────────


def _log_window(hours: int = 24) -> str:
    if not LOG_PATH.exists():
        return ""
    # Local-time prefixes in the log; a 1h skew on a 24h window is fine.
    since_local = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")
    keep = []
    with LOG_PATH.open(errors="replace") as fh:
        for line in fh:
            if re.match(r"\d{4}-", line) and line[:19] >= since_local:
                keep.append(line)
    return "".join(keep)


async def collect() -> dict:
    from sqlalchemy import text
    from services.database import async_session

    async with async_session() as session:
        row = (await session.execute(text(
            "select count(*) filter (where valid_until is null or valid_until > (now() at time zone 'utc')) as live, "
            "count(*) filter (where (valid_until is null or valid_until > (now() at time zone 'utc')) and used_count = 0) as unused_live, "
            "count(*) filter (where created_at > (now() at time zone 'utc') - interval '24 hours') as last_24h, "
            "count(*) filter (where created_at > (now() at time zone 'utc') - interval '7 days' "
            "  and (valid_until is null or valid_until > (now() at time zone 'utc'))) as kept_7d "
            "from memories"
        ))).one()
        # The honest counters (live rows only).
        honest = (await session.execute(text(
            "select count(*) filter (where coalesce(shown_count, 0) = 0) as never_shown, "
            "count(*) filter (where shown_count > 0 and used_count = 0) as shown_never_cited, "
            "coalesce(sum(used_count), 0) as cited, coalesce(sum(shown_count), 0) as shown, "
            "count(*) filter (where origin in ('thought', 'did')) as own, "
            "count(*) filter (where origin in ('thought', 'did') and shown_count > 0) as own_shown, "
            "count(*) filter (where created_at <= (now() at time zone 'utc') - interval '14 days' "
            "  and created_at > (now() at time zone 'utc') - interval '60 days') as aged, "
            "count(*) filter (where created_at <= (now() at time zone 'utc') - interval '14 days' "
            "  and created_at > (now() at time zone 'utc') - interval '60 days' "
            "  and coalesce(access_count, 0) = 0) as aged_never "
            "from memories where valid_until is null or valid_until > (now() at time zone 'utc')"
        ))).one()
        by_source = (await session.execute(text(
            "select coalesce(c.source, 'unknown'), count(*) from memories m "
            "left join conversations c on c.id = m.source_conversation_id "
            "where m.created_at > (now() at time zone 'utc') - interval '24 hours' group by 1"
        ))).all()
        ckpt_bytes = (await session.execute(text(
            "select coalesce(sum(pg_total_relation_size(relid)),0)::bigint from pg_stat_user_tables "
            "where relname in ('checkpoints','checkpoint_blobs','checkpoint_writes')"
        ))).scalar_one()

    window = _log_window()
    return {
        "memories_last_24h": int(row.last_24h),
        "memories_kept_per_day": round(int(row.kept_7d) / 7, 1),
        "memories_by_source": {k: int(v) for k, v in by_source},
        "live": int(row.live),
        "unused_live": int(row.unused_live),
        "never_shown_live": int(honest.never_shown),
        "shown_never_cited_live": int(honest.shown_never_cited),
        "cited_per_100_shown": round(100 * int(honest.cited) / int(honest.shown), 1) if int(honest.shown) else 0.0,
        "own_live": int(honest.own),
        "own_shown_live": int(honest.own_shown),
        "aged_14_60": int(honest.aged),
        "aged_14_60_never_retrieved": int(honest.aged_never),
        "entity_ok": window.count("[ENTITY] ok "),
        "entity_timeouts": window.count("[ENTITY] timed out"),
        "checkpoint_mb": int(ckpt_bytes) // (1024 * 1024),
        "disk_free_gb": shutil.disk_usage("/").free // (1024 ** 3),
    }


async def record(m: dict, verdict: dict) -> Optional[int]:
    """One ``memory_report`` ledger row (``source="script"``, ``outcome="ok"``,
    the verdict as its reason). Returns the row id, None if the write failed."""
    from services import event_ledger

    return await event_ledger.record_event_now(
        kind="memory_report", source="script", outcome="ok", reason=verdict["status"],
        detail=summary_counts(m, verdict),
    )


async def main_async(push: bool) -> int:
    from dotenv import load_dotenv
    load_dotenv(BACKEND_DIR.parent / ".env")

    metrics = await collect()
    verdict = assess(metrics)
    title, body = format_push(verdict)
    print(title)
    print(body)

    if not push:
        print("(no --push: not recorded)")
        return 0

    row_id = await record(metrics, verdict)
    if row_id is None:
        print("could not write the memory_report ledger row", file=sys.stderr)
        return 1
    print(f"recorded as ledger_events row {row_id} (kind memory_report); /api/health/report shows it")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--push", action="store_true",
                        help="record the report as a memory_report ledger row (the name the LaunchAgent passes)")
    args = parser.parse_args()
    return asyncio.run(main_async(push=args.push))


if __name__ == "__main__":
    sys.exit(main())
