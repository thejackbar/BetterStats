"""For the campaign suites written before the first email waited for the send time.

Those suites test recipients, the log, live edits, duplicating and so on, and assume the first email (0 days after the club
joins) goes out on the first pass. Since v9.174.9 it goes out at the send time today if that is still ahead, otherwise the
next day, which is what ``verify_comms_first_email_timing`` proves. Rather than rewrite every clock in every other suite,
call ``immediate_first_email(eng)`` right after importing the engine: it keeps the old immediate behaviour for THIS
process only. Nothing in the app imports this.
"""
from __future__ import annotations


def immediate_first_email(eng) -> None:
    real = eng.compute_due

    def due(seq, step, enrol, window, now):
        if (step.get("anchor") or "enrolment") == "enrolment" and int(step.get("offset_days") or 0) == 0:
            return "at", enrol.enrolled_at
        return real(seq, step, enrol, window, now)

    eng.compute_due = due
