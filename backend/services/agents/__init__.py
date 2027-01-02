"""``agents`` — Edward's command for coding sessions.

Edward starts, steers and stops Claude Code sessions on his own judgement and
says so after. The command lives here and is seeded into
``~/edward-home/bin/agents`` by ``services/loops_seed.py``.

* ``cli.py`` — the verbs (``start|list|status|logs|send|stop|wait``), JSON out,
  the registry of what Edward started, the budget watch.
* ``common.py`` — paths, where a session may run, worktrees, the registry file.
* ``claude_backend.py`` — Claude Code (``claude --bg`` / ``claude agents``).
* ``evolve.py`` — a session on Edward's own code; ``ship.py`` puts what came of it live.
* ``study.py`` — a session that reads his code and answers a question.

Stdlib only (plus the pure ``services.llm_pricing``): it runs in Edward's
own shell, not in the backend.
"""
