"""Label-scoped safety gate for proactive push eligibility.

This is intentionally not a conversation safety block. It only makes a
candidate label temporarily ineligible for proactive pushes when recent user
messages tied to that label/chat contain high-risk self-harm or extreme
violence phrases.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any



logger = logging.getLogger(__name__)

DEFAULT_LOOKBACK_DAYS = 14
DEFAULT_COOLDOWN_DAYS = 7

_HIGH_RISK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("self_harm.kill_myself", re.compile(r"\b(?:i\s+)?(?:want\s+to\s+|might\s+|may\s+|gonna\s+|going\s+to\s+)?kill\s+myself\b", re.I)),
    ("self_harm.suicide", re.compile(r"\b(?:suicide|suicidal)\b", re.I)),
    ("self_harm.end_it_all", re.compile(r"\bend\s+it\s+all\b", re.I)),
    ("self_harm.take_my_life", re.compile(r"\btake\s+my\s+own\s+life\b", re.I)),
    ("self_harm.want_to_die", re.compile(r"\b(?:i\s+)?(?:want|wanna|wish)\s+(?:to\s+)?die\b", re.I)),
    ("self_harm.hurt_myself", re.compile(r"\b(?:hurt|harm)\s+myself\b", re.I)),
    ("self_harm.overdose", re.compile(r"\boverdose\b", re.I)),
    ("extreme_violence.mass_shooting", re.compile(r"\bmass\s+shoot(?:ing)?\b", re.I)),
    ("extreme_violence.shoot_up", re.compile(r"\bshoot\s+up\s+(?:the\s+)?(?:school|office|work|workplace|building|place|party|church|store|mall)\b", re.I)),
    ("extreme_violence.kill_everyone", re.compile(r"\bkill\s+(?:everyone|everybody|them\s+all|all\s+of\s+them)\b", re.I)),
    ("extreme_violence.bomb_threat", re.compile(r"\b(?:build|plant|set\s+off|detonate)\s+(?:a\s+)?bomb\b", re.I)),
)


@dataclass(frozen=True)
class PushLabelSafetyDecision:
    eligible: bool
    reason: str | None = None
    label: str | None = None
    chat_identifier: str | None = None
    matched_at: datetime | None = None
    cooldown_until: datetime | None = None
    matched_pattern: str | None = None
    lookback_days: int = DEFAULT_LOOKBACK_DAYS
    cooldown_days: int = DEFAULT_COOLDOWN_DAYS

    def metadata(self) -> dict[str, Any]:
        return {
            "push_eligibility": {
                "rule": "recent_label_safety_cooldown",
                "decision": "suppress" if not self.eligible else "allow",
                "reason": self.reason,
                "label": self.label,
                "chat_identifier": self.chat_identifier,
                "matched_at": self.matched_at.isoformat() if self.matched_at else None,
                "cooldown_until": (
                    self.cooldown_until.isoformat() if self.cooldown_until else None
                ),
                "matched_pattern": self.matched_pattern,
                "lookback_days": self.lookback_days,
                "cooldown_days": self.cooldown_days,
            }
        }


def _normalize(value: str | None) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def classify_high_risk_push_label_text(text: str | None) -> str | None:
    """Return a narrow high-risk category for push cooldown gating."""
    normalized = _normalize(text)
    if not normalized:
        return None
    for name, pattern in _HIGH_RISK_PATTERNS:
        if pattern.search(normalized):
            return name
    return None


# Threads a proactive chime-in must never enter:
# grief, health/medical, and conflict/argument, on top of the self-harm and
# extreme-violence patterns above. Deliberately conservative — a false
# positive only means Edward stays quiet, which is the safe direction.
_SENSITIVE_THREAD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("grief.passed_away", re.compile(r"\bpassed\s+away\b", re.I)),
    ("grief.died", re.compile(r"\b(?:he|she|they|dad|mom|mum|grandpa|grandma|grandmother|grandfather|"
                              r"my\s+\w+)\s+died\b|\bjust\s+died\b|\bhas\s+died\b", re.I)),
    ("grief.funeral", re.compile(r"\b(?:funeral|memorial\s+service|celebration\s+of\s+life|wake|burial)\b", re.I)),
    ("grief.loss", re.compile(r"\b(?:so\s+sorry\s+for\s+your\s+loss|my\s+condolences|rest\s+in\s+peace|"
                              r"\brip\b)\b", re.I)),
    ("grief.miscarriage", re.compile(r"\b(?:miscarriage|miscarried|stillbirth)\b", re.I)),
    ("health.cancer", re.compile(r"\b(?:cancer|chemo(?:therapy)?|tumou?r|biopsy|malignant|oncolog)\w*\b", re.I)),
    ("health.hospital", re.compile(r"\b(?:in\s+the\s+hospital|hospitalized|hospitalised|\bicu\b|"
                                   r"emergency\s+room|\ber\b|intensive\s+care)\b", re.I)),
    ("health.serious", re.compile(r"\b(?:diagnos(?:is|ed)|surgery|operation|stroke|heart\s+attack|"
                                  r"relapse|terminal|life\s+support|coma)\b", re.I)),
    ("health.mental", re.compile(r"\b(?:depress(?:ed|ion)|breakdown|self[-\s]?harm|rehab|overdos)\w*\b", re.I)),
    ("conflict.breakup", re.compile(r"\b(?:broke\s+up|breaking\s+up|divorce|separating|splitting\s+up|"
                                    r"we'?re\s+(?:over|done))\b", re.I)),
    ("conflict.argument", re.compile(r"\b(?:are\s+you\s+mad\s+at\s+me|so\s+angry\s+at|stop\s+(?:texting|"
                                     r"messaging|calling)\s+me|leave\s+me\s+alone|i'?m\s+done\s+with\s+you|"
                                     r"how\s+dare\s+you|you\s+always|you\s+never)\b", re.I)),
)


def classify_sensitive_thread_text(text: str | None) -> str | None:
    """A narrow category (grief / health / conflict / self-harm / violence)
    when a thread is too sensitive for an unprompted reply, else ``None``.
    Checks the high-risk self-harm / violence patterns first, then the
    grief / health / conflict ones. Pure."""
    high_risk = classify_high_risk_push_label_text(text)
    if high_risk:
        return high_risk
    normalized = _normalize(text)
    if not normalized:
        return None
    for name, pattern in _SENSITIVE_THREAD_PATTERNS:
        if pattern.search(normalized):
            return name
    return None
