#!/usr/bin/env python3
"""Set up phone calls on ElevenLabs: import Edward's Twilio
number, create the HMAC post-call webhook, create or update the base agent.

    cd backend && .venv/bin/python scripts/provision_calls.py --dry-run
    cd backend && .venv/bin/python scripts/provision_calls.py

Reads ``ELEVENLABS_API_KEY``, ``TWILIO_ACCOUNT_SID``, ``TWILIO_AUTH_TOKEN``,
``TWILIO_PHONE_NUMBER`` (and, to reuse what exists, ``ELEVENLABS_AGENT_ID``,
``ELEVENLABS_PHONE_NUMBER_ID``, ``ELEVENLABS_WEBHOOK_ID``) from the
environment or ``.env``. ``--dry-run`` prints the requests with
secrets masked and sends nothing.

**Answering** (``services/call_answer.py``): ``--answering agent``
creates the agent that picks up when somebody rings, or updates it in place;
``--answering on`` puts it on the number, ``--answering off`` takes it off again
(nobody picks up; his own calls are not touched). Deploy the backend with
``ELEVENLABS_ANSWER_AGENT_ID`` and ``ELEVENLABS_ANSWER_SECRET`` set before
turning it on: a call waits for our answer.

**Asking him mid-call** (``services/call_ask.py``): both agents get
the ``ask_edward`` tool, one record on ElevenLabs that carries the answering
secret. Deploy the backend first, then ``--answering agent`` and
``--agent-only``; running them again changes nothing.

Prints the env lines to add. Secrets it did not create are never printed;
the webhook secret it creates is written to ``--secret-file`` (0600), never
to the terminal.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

DEFAULT_SECRET_FILE = Path.home() / ".edward-health" / "elevenlabs_webhook_secret"
ANSWER_SECRET_FILE = Path.home() / ".edward-health" / "elevenlabs_answer_secret"
TOOL = "<ask_edward>"                    # its id, in a dry run


def _load_env() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(BACKEND.parent / ".env")
        load_dotenv(BACKEND / ".env")
    except Exception:
        pass


def _write_secret(path: Path, secret: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(secret + "\n")
    os.chmod(path, 0o600)


async def _answering(args) -> int:
    """``--answering agent|on|off``."""
    from services import call_answer as ca, call_ask, call_service as cs

    env = {k: cs._env(k) for k in ("ELEVENLABS_API_KEY", "ELEVENLABS_AGENT_ID", "ELEVENLABS_PHONE_NUMBER_ID",
                                   "ELEVENLABS_WEBHOOK_ID", ca.AGENT_ENV, ca.SECRET_ENV)}
    need = {"agent": ["ELEVENLABS_AGENT_ID", "ELEVENLABS_WEBHOOK_ID"], "off": ["ELEVENLABS_PHONE_NUMBER_ID"],
            "on": ["ELEVENLABS_PHONE_NUMBER_ID", ca.AGENT_ENV, ca.SECRET_ENV]}[args.answering]
    missing = [k for k in need + ([] if args.dry_run else ["ELEVENLABS_API_KEY"]) if not env[k]]
    if missing:
        print(f"Not set: {', '.join(missing)}", file=sys.stderr)
        return 2
    if args.answering != "agent":
        agent = env[ca.AGENT_ENV] if args.answering == "on" else None
        if args.dry_run:
            print(f"Dry run: nothing sent. PATCH /v1/convai/phone-numbers/{env['ELEVENLABS_PHONE_NUMBER_ID']} "
                  f"{json.dumps({'agent_id': agent})}")
            return 0
        now = await ca.assign(env["ELEVENLABS_PHONE_NUMBER_ID"], agent)
        print(f"The number is answered by {now}." if now else
              f"Nobody answers the number. The apps show \"Ring me\" until {ca.AGENT_ENV} is commented out in the "
              ".env and the backend has restarted; keep its value, `--answering on` needs it.")
        return 0 if now == agent else 1
    if args.dry_run:
        print("Dry run: nothing sent. The agent (its voice, hearing and model come from the calling agent) and the "
              "tool it shares with it:\n")
        print(json.dumps(ca.build_answer_agent_body(
            webhooks=ca.webhooks_for("<the secret>", env["ELEVENLABS_WEBHOOK_ID"]), tool_ids=[TOOL]), indent=2))
        print(json.dumps(call_ask.tool_config("<the secret>"), indent=2))
        return 0
    path, kept = Path(args.answer_secret_file).expanduser(), []

    def keep(secret: str) -> None:
        _write_secret(path, secret)
        kept.append(path)

    agent_id = await ca.provision(agent_id=env[ca.AGENT_ENV] or None, calling_agent_id=env["ELEVENLABS_AGENT_ID"],
                                  webhook_id=env["ELEVENLABS_WEBHOOK_ID"], keep_secret=keep,
                                  new_secret=args.new_secret)
    print("Done; the number is as it was. The .env needs:")
    print(f"  {ca.AGENT_ENV}={agent_id}")
    print(f"  {ca.SECRET_ENV}=" + (f"<the value in {path} (0600); delete the file after>" if kept else
                                   "<unchanged>" if env[ca.SECRET_ENV] else
                                   "<not set here; if it is lost, --new-secret makes another>"))
    return 0


async def _tools(calling_agent_id: str, dry_run: bool) -> Optional[List[str]]:
    """The calling agent's tools with ``ask_edward`` among them, made if need be;
    None when nobody answers the phone yet: its secret is the answering agent's."""
    from services import call_answer as ca, call_ask, call_service as cs

    answering = cs._env(ca.AGENT_ENV)
    if not answering:
        print("The calling agent gets no ask_edward yet: run --answering agent, then --agent-only.", file=sys.stderr)
        return None
    if dry_run:
        return [TOOL]
    now, other = [await cs._request("GET", f"/v1/convai/agents/{a}") for a in (calling_agent_id, answering)]
    return await call_ask.tools_for(now, ca.secret_of((other.get("platform_settings") or {}).get("workspace_overrides")))


async def _run(args) -> int:
    from services import call_ask, call_service as cs

    if args.answering:
        return await _answering(args)

    env = {k: (os.getenv(k) or "").strip() for k in (
        "ELEVENLABS_API_KEY", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER",
        "ELEVENLABS_AGENT_ID", "ELEVENLABS_PHONE_NUMBER_ID", "ELEVENLABS_WEBHOOK_ID", "ELEVENLABS_VOICE_ID")}
    if args.agent_only:
        # Update the live agent in place: prompt, tools (end_call, voicemail
        # detection, ask_edward) and Edward's own voice; its number and webhook stay.
        need = ["ELEVENLABS_AGENT_ID"] + ([] if args.dry_run else ["ELEVENLABS_API_KEY"])
        missing = [k for k in need if not env[k]]
        if missing:
            print(f"Not set: {', '.join(missing)}", file=sys.stderr)
            return 2
        if not env["ELEVENLABS_VOICE_ID"]:
            print("ELEVENLABS_VOICE_ID is not set: the agent keeps whatever voice it has.", file=sys.stderr)
        plan = cs.provision_plan(
            twilio_number="", twilio_sid="", twilio_token="", agent_id=env["ELEVENLABS_AGENT_ID"],
            webhook_id=env["ELEVENLABS_WEBHOOK_ID"] or None, llm=args.llm,
            voice_id=env["ELEVENLABS_VOICE_ID"] or None, agent_only=True,
            tool_ids=await _tools(env["ELEVENLABS_AGENT_ID"], args.dry_run))
        if args.dry_run:
            print("Dry run: nothing sent. The tool, then the agent:\n")
            print(json.dumps(call_ask.tool_config("<the answering secret>"), indent=2))
            print(cs.render_plan(plan))
            return 0
        out = await cs.run_provision(plan)
        print(f"Updated agent {out.get('agent_id')} in place (voice {env['ELEVENLABS_VOICE_ID'] or 'unchanged'}).")
        return 0
    need = ["TWILIO_PHONE_NUMBER"] + ([] if env["ELEVENLABS_PHONE_NUMBER_ID"] else ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"])
    if not args.dry_run:
        need.append("ELEVENLABS_API_KEY")
    missing = [k for k in need if not env[k]]
    if missing:
        print(f"Not set: {', '.join(missing)}", file=sys.stderr)
        return 2

    phone_id = env["ELEVENLABS_PHONE_NUMBER_ID"] or None
    if not phone_id and not args.dry_run:
        phone_id = await cs.find_imported_number(env["TWILIO_PHONE_NUMBER"])
        if phone_id:
            print(f"The number is already in ElevenLabs ({phone_id}); not importing it again.")

    plan = cs.provision_plan(
        twilio_number=env["TWILIO_PHONE_NUMBER"], twilio_sid=env["TWILIO_ACCOUNT_SID"],
        twilio_token=env["TWILIO_AUTH_TOKEN"], agent_id=env["ELEVENLABS_AGENT_ID"] or None,
        webhook_id=env["ELEVENLABS_WEBHOOK_ID"] or None, webhook_url=args.webhook_url, llm=args.llm,
        phone_number_id=phone_id, voice_id=env["ELEVENLABS_VOICE_ID"] or None,
        tool_ids=await _tools(env["ELEVENLABS_AGENT_ID"], args.dry_run) if env["ELEVENLABS_AGENT_ID"] else None,
    )
    if args.dry_run:
        print("Dry run: nothing sent. The requests, secrets masked:\n")
        print(cs.render_plan(plan))
        return 0

    out = await cs.run_provision(plan)
    print("Done. Set these in .env, then kickstart the backend:")
    print(f"  ELEVENLABS_AGENT_ID={out.get('agent_id') or env['ELEVENLABS_AGENT_ID']}")
    print(f"  ELEVENLABS_PHONE_NUMBER_ID={out.get('phone_number_id') or phone_id}")
    if out.get("webhook_id"):
        print(f"  ELEVENLABS_WEBHOOK_ID={out['webhook_id']}")
    if out.get("webhook_secret"):
        _write_secret(Path(args.secret_file).expanduser(), out["webhook_secret"])
        print(f"  ELEVENLABS_WEBHOOK_SECRET=<the value in {args.secret_file} (0600); delete the file after>")
    elif not env["ELEVENLABS_WEBHOOK_ID"]:
        print("  ELEVENLABS_WEBHOOK_SECRET=<ElevenLabs returned none: copy it from the webhook in the dashboard>")
    else:
        print("  ELEVENLABS_WEBHOOK_SECRET=<unchanged: the existing webhook's secret>")
    return 0


def main(argv=None) -> int:
    from services import call_service as cs

    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--dry-run", action="store_true", help="print the requests (secrets masked), send nothing")
    p.add_argument("--agent-only", action="store_true",
                   help="only PATCH the existing agent (ELEVENLABS_AGENT_ID): prompt, tools (ask_edward too) and voice")
    p.add_argument("--llm", default=cs.DEFAULT_LLM, help=f"the agent's LLM (default {cs.DEFAULT_LLM})")
    p.add_argument("--webhook-url", default=cs.default_webhook_url(),
                   help="where a finished call is posted (default: EDWARD_PUBLIC_BASE_URL + its path)")
    p.add_argument("--secret-file", default=str(DEFAULT_SECRET_FILE),
                   help="where a newly created webhook secret is written (0600)")
    p.add_argument("--answering", choices=("agent", "on", "off"),
                   help="agent: create or update the agent that picks up; on / off: put it on the number, or take it off")
    p.add_argument("--answer-secret-file", default=str(ANSWER_SECRET_FILE),
                   help="where a newly created answering secret is written (0600)")
    p.add_argument("--new-secret", action="store_true",
                   help="with --answering agent: replace the answering secret (the old one stops working at once)")
    args = p.parse_args(argv)
    _load_env()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
