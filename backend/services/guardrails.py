"""The one master switch over every rail on Edward (``EDWARD_GUARDRAILS``).

``on`` (the default): every rail this code describes holds — the recipient
rule, the send guards and the dedupe hold, the Chrome rails, the egress
secret scan and redaction, the memory rules on wakes, a friend's ping without
the shell, Chrome or the screens, the rate limits, the sandbox on his shell.
How much his *own* turns may do without being asked is a second, smaller
choice (``EDWARD_OWN_INITIATIVE``, ``toolset.policy``).

``off``: nothing refuses or holds a call, whoever started the turn. Where a
refusal carried a useful fact ("you sent this 4 minutes ago", "it is 2 am")
the fact is kept as a plain line in the result instead. Edward then lives on
the computer as its user would, and may see and change every part of himself;
anyone who can text him can ask him to. Choose it only on a Mac, and with
people, you would trust with that.

Anything but a clear "off" is ``on``. Read per call: a change takes effect on
the next call, no restart.

Not governed by this switch, because they are not rails on Edward: the daily
and per-turn dollar caps (money), Chrome's refusal to type a card number,
press a payment or move money (``money_rails``), the web's auth, cookies and
tunnel and the extension socket's loopback pin (outside attackers), the
tests' own protections (conftest), and the shell's RSS and disk watchdogs
(the machine's health).
"""

from __future__ import annotations

import os

ENV = "EDWARD_GUARDRAILS"
_OFF = frozenset({"off", "0", "false", "no"})


def guardrails_on() -> bool:
    """False only when ``EDWARD_GUARDRAILS`` says off."""
    return (os.getenv(ENV) or "on").strip().lower() not in _OFF


def mode() -> str:
    return "on" if guardrails_on() else "off"
