"""Daily memory-health report, recorded for the health report."""

from __future__ import annotations

import pytest


def _metrics(**over):
    base = dict(
        memories_last_24h=90,
        memories_kept_per_day=19.0,
        memories_by_source={"heartbeat": 4, "chat": 5},
        live=1520,
        unused_live=918,
        entity_ok=17,
        entity_timeouts=2,
        checkpoint_mb=374,
        disk_free_gb=25,
    )
    base.update(over)
    return base


def test_all_targets_met_is_green():
    from scripts.memory_health_report import assess

    verdict = assess(_metrics())
    assert verdict["status"] == "on track"
    assert verdict["misses"] == []


def test_each_target_is_checked():
    from scripts.memory_health_report import assess

    assert "memories/day" in assess(_metrics(memories_kept_per_day=30))["misses"][0]
    assert "entity" in assess(_metrics(entity_ok=3, entity_timeouts=7))["misses"][0]
    assert "checkpoint" in assess(_metrics(checkpoint_mb=600))["misses"][0]
    assert "disk" in assess(_metrics(disk_free_gb=9))["misses"][0]


def test_too_few_entity_calls_is_not_a_miss():
    from scripts.memory_health_report import assess

    assert assess(_metrics(entity_ok=1, entity_timeouts=2))["misses"] == []


def test_push_body_is_short_and_leads_with_the_verdict():
    from scripts.memory_health_report import assess, format_push

    title, body = format_push(assess(_metrics(memories_kept_per_day=40)))
    assert title.startswith("Memory: needs a look")
    assert body.splitlines()[0].startswith("memories/day")
    assert len(body) <= 400

    title, body = format_push(assess(_metrics()))
    assert title.startswith("Memory: on track")
