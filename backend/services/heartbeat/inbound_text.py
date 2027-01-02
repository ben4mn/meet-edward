"""The text of an inbound message, as the heartbeat cycle prepares it.

* ``MENTION_PATTERN``: what counts as an ``@edward`` (the mind path's
  identity filter).
* ``normalize_inbound_message``: strips an SMS opt-out / compliance footer
  ("Reply STOP to cancel. Msg & data rates may apply") from the tail of an
  inbound SMS/iMessage/WhatsApp body, keeps the original in
  ``raw_data.full_text`` and the cleaned body in ``raw_data.normalized_body``
  (what the mind reads first), and logs ``heartbeat_sms_message_normalized``.

Moved out of the old triage module in, unchanged.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from services.database import HeartbeatEventModel

logger = logging.getLogger(__name__)

MENTION_PATTERN = re.compile(r"@edward\b", re.IGNORECASE)

SMS_COMPLIANCE_FOOTER_PATTERNS = [
    (re.compile(r"\breply\s+stop(?:\s+to\s+(?:cancel|opt\s*out|unsubscribe|end|quit))?\b", re.IGNORECASE), "reply_stop"),
    (re.compile(r"\bstop\s+to\s+(?:cancel|opt\s*out|unsubscribe|end|quit)\b", re.IGNORECASE), "stop_to_opt_out"),
    (re.compile(r"\b(?:text|reply)\s+(?:help|info)\s+for\s+(?:help|info)\b", re.IGNORECASE), "help_disclosure"),
    (re.compile(r"\bmsg\s*&\s*data\s+rates\s+may\s+apply\b", re.IGNORECASE), "msg_data_rates"),
    (re.compile(r"\bmessage\s+and\s+data\s+rates\s+may\s+apply\b", re.IGNORECASE), "message_data_rates"),
    (re.compile(r"\b(?:terms|privacy)(?:\s*:|\s+at)?\s*(?:https?://\S+|www\.\S+)\b", re.IGNORECASE), "terms_privacy_link"),
    (re.compile(r"\b(?:sent|powered)\s+by\s+(?:short\s*code|sms)\b", re.IGNORECASE), "short_code_disclosure"),
]

SMS_COMPLIANCE_FOOTER_MAX_LINES = 5


def _raw_data_dict(event: HeartbeatEventModel) -> dict:
    if not event.raw_data:
        return {}
    try:
        payload = json.loads(event.raw_data)
    except (TypeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _raw_message_text(event: HeartbeatEventModel) -> str:
    """Original inbound text before local normalization."""
    if event.raw_data:
        try:
            payload = json.loads(event.raw_data)
        except (TypeError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict):
            full_text = payload.get("full_text")
            if isinstance(full_text, str) and full_text.strip():
                return full_text.strip()
    return (event.summary or "").strip()


def split_sms_compliance_footer(text: str) -> tuple[str, list[str], list[str]]:
    """Strip common SMS opt-out/compliance boilerplate from the tail only."""
    original = text or ""
    if not original.strip():
        return "", [], []

    lines = original.splitlines()
    stripped_lines = list(lines)
    footer_lines: list[str] = []
    matched_terms: list[str] = []

    while stripped_lines and len(footer_lines) < SMS_COMPLIANCE_FOOTER_MAX_LINES:
        candidate = stripped_lines[-1].strip()
        if not candidate:
            footer_lines.insert(0, stripped_lines.pop())
            continue

        line_terms = [
            label
            for pattern, label in SMS_COMPLIANCE_FOOTER_PATTERNS
            if pattern.search(candidate)
        ]
        compact_short_code_disclosure = (
            len(candidate) <= 120
            and re.search(r"\b(?:stop|help)\b", candidate, re.IGNORECASE)
            and re.search(r"\b(?:msg|message|data|rates|terms|privacy)\b", candidate, re.IGNORECASE)
        )
        if not line_terms and not compact_short_code_disclosure:
            break
        if compact_short_code_disclosure:
            line_terms.append("short_code_disclosure")
        matched_terms.extend(line_terms)
        footer_lines.insert(0, stripped_lines.pop())

    cleaned = "\n".join(stripped_lines).strip()
    if not footer_lines:
        inline_match = None
        for pattern, label in SMS_COMPLIANCE_FOOTER_PATTERNS:
            matches = list(pattern.finditer(original))
            if matches:
                match = matches[-1]
                tail = original[match.start():].strip()
                if len(tail) <= 180 and match.start() >= max(0, len(original) - 220):
                    inline_match = (match.start(), tail, label)
                    break
        if inline_match:
            start, tail, label = inline_match
            cleaned = original[:start].rstrip(" \n\t.;-")
            footer_lines = [tail]
            matched_terms = [label]

    return cleaned, [line.strip() for line in footer_lines if line.strip()], list(dict.fromkeys(matched_terms))


def _set_event_raw_data(event: HeartbeatEventModel, payload: dict) -> None:
    event.raw_data = json.dumps(payload, default=str)


def normalize_inbound_message(event: HeartbeatEventModel) -> Optional[dict]:
    """Persist cleaned body + footer metadata before feature scoring."""
    if event.source not in {"imessage", "sms", "whatsapp"}:
        return None
    if event.is_from_user:
        return None

    original_text = _raw_message_text(event)
    cleaned, footer_lines, matched_terms = split_sms_compliance_footer(original_text)
    if not footer_lines:
        return None

    payload = _raw_data_dict(event)
    payload.setdefault("full_text", original_text)
    payload["normalized_body"] = cleaned
    payload["normalization"] = {
        **(payload.get("normalization") if isinstance(payload.get("normalization"), dict) else {}),
        "sms_footer_stripped": True,
        "sms_compliance_footer_detected": True,
        "stripped_footer_lines": footer_lines,
        "reason_codes": ["sms_footer_stripped", "sms_compliance_footer_detected"],
        "matched_terms": matched_terms,
    }
    _set_event_raw_data(event, payload)
    if cleaned:
        event.summary = cleaned

    metadata = {
        "event_id": event.id,
        "sender": event.sender,
        "chat_identifier": event.chat_identifier,
        "reason_codes": ["sms_footer_stripped", "sms_compliance_footer_detected"],
        "matched_terms": matched_terms,
        "stripped_footer_line_count": len(footer_lines),
        "cleaned_body_empty": not bool(cleaned.strip()),
    }
    logger.info(
        "heartbeat_sms_message_normalized %s",
        json.dumps(metadata, default=str, sort_keys=True),
    )
    return payload["normalization"]
