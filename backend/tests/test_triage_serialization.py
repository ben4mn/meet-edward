"""A heartbeat cycle serialises rows that hold datetimes."""

import io
import traceback
from contextlib import redirect_stdout

from services.heartbeat.heartbeat_service import _log_triage_loop_error


def test_triage_loop_error_logs_traceback():
    """The loop error handler must include a traceback, not just str(e)."""
    buf = io.StringIO()
    try:
        raise TypeError("Object of type datetime is not JSON serializable")
    except TypeError as e:
        with redirect_stdout(buf):
            _log_triage_loop_error(e)
    out = buf.getvalue()
    assert "Object of type datetime" in out
    assert "Traceback" in out
