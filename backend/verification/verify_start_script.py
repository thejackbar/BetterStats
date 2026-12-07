"""Verification: the container entrypoint scripts/start.sh.

Runs the real script under `sh` with stub `alembic` and `uvicorn` programs on PATH, so each case is a precise
sequence of exit statuses and signals:

  * migrations that fail are run again, then the API starts; after BOOT_MAX_ATTEMPTS they stop the container
    with the migration's status and the API is never started;
  * an API start-up that exits 3 (uvicorn's start-up failure, what a boot DDL lock timeout produces) is started
    again; any other exit status is passed straight through and not retried (a crash is not a boot that waited);
  * a clean exit 0 ends the container with 0;
  * a stop signal (SIGTERM, as `docker stop` sends) reaches the API process, the script waits for it, passes on its
    status and does not start it again, also while a migration or a retry pause is in progress;
  * the API is started with the graceful-shutdown timeout, and the bound is configurable.

Needs only `sh`; no database.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "start.sh"
FAIL = 0


def check(label, got, want=True):
    global FAIL
    ok = got == want
    if not ok:
        FAIL += 1
    print(f"  {'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {got!r}, want {want!r}"))


def ok(label, cond, detail=None):
    global FAIL
    if not cond:
        FAIL += 1
    print(f"  {'ok  ' if cond else 'FAIL'} {label}" + ("" if cond else f"   {detail!r}"))


def make_env(tmp: Path, alembic_codes, uvicorn_codes, uvicorn_hang=False, alembic_hang=False):
    """Stub programs: each call takes the next status from its list (the last one repeats) and logs its arguments."""
    bin_ = tmp / "bin"
    bin_.mkdir()
    for name, codes, hang in (("alembic", alembic_codes, alembic_hang), ("uvicorn", uvicorn_codes, uvicorn_hang)):
        (tmp / f"{name}.codes").write_text("\n".join(str(c) for c in codes) + "\n")
        (bin_ / name).write_text(f"""#!/bin/sh
echo "$@" >> "{tmp}/{name}.calls"
n=$(wc -l < "{tmp}/{name}.calls")
code=$(sed -n "${{n}}p" "{tmp}/{name}.codes")
[ -z "$code" ] && code=$(tail -n 1 "{tmp}/{name}.codes")
if [ "{int(hang)}" = "1" ]; then
  echo $$ > "{tmp}/{name}.pid"
  trap 'echo got-term >> "{tmp}/{name}.events"; exit {{TERM_CODE}}' TERM
  while :; do sleep 0.1; done
fi
exit "$code"
""".replace("{TERM_CODE}", "0"))
        (bin_ / name).chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_}:{env['PATH']}"
    env["BOOT_RETRY_PAUSE"] = "0.05"
    return env


def calls(tmp: Path, name: str):
    f = tmp / f"{name}.calls"
    return f.read_text().splitlines() if f.exists() else []


def run(alembic_codes, uvicorn_codes, extra_env=None, timeout=20):
    tmp = Path(tempfile.mkdtemp())
    env = make_env(tmp, alembic_codes, uvicorn_codes)
    env.update(extra_env or {})
    p = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=timeout)
    return tmp, p


def t_migrations():
    tmp, p = run([0], [0])
    check("clean migrations then a clean API exit end with 0", p.returncode, 0)
    check("alembic is asked for head", calls(tmp, "alembic"), ["upgrade head"])
    check("the API is started once", len(calls(tmp, "uvicorn")), 1)

    tmp, p = run([1, 1, 0], [0])
    check("migrations that fail twice are run a third time", len(calls(tmp, "alembic")), 3)
    check("and then the API starts", (len(calls(tmp, "uvicorn")), p.returncode), (1, 0))
    ok("each retry says so on stderr", p.stderr.count("migrations failed (exit 1)") == 2, p.stderr)

    tmp, p = run([7], [0], {"BOOT_MAX_ATTEMPTS": "3"})
    check("migrations that never succeed stop after the bound", len(calls(tmp, "alembic")), 3)
    check("with the migration's own status", p.returncode, 7)
    check("and the API is never started", len(calls(tmp, "uvicorn")), 0)


def t_api():
    tmp, p = run([0], [3, 3, 0])
    check("an API start-up that exits 3 is started again", len(calls(tmp, "uvicorn")), 3)
    check("migrations are not repeated for an API retry", len(calls(tmp, "alembic")), 1)
    check("and the final clean exit ends with 0", p.returncode, 0)

    tmp, p = run([0], [1, 0])
    check("any other failure status is passed through, not retried", (len(calls(tmp, "uvicorn")), p.returncode), (1, 1))

    tmp, p = run([0], [137, 0])
    check("a killed API (137) is not retried either", (len(calls(tmp, "uvicorn")), p.returncode), (1, 137))

    tmp, p = run([0], [3], {"BOOT_MAX_ATTEMPTS": "4"})
    check("an API that never starts stops after the bound", len(calls(tmp, "uvicorn")), 4)
    check("with status 3", p.returncode, 3)

    tmp, p = run([0], [0])
    args = calls(tmp, "uvicorn")[0]
    ok("the API gets host, port and app", "app.main:app --host 0.0.0.0 --port 8000" in args, args)
    ok("and the graceful shutdown bound (8 s, under Docker's 10)", "--timeout-graceful-shutdown 8" in args, args)
    tmp, p = run([0], [0], {"BOOT_GRACEFUL_SHUTDOWN": "5"})
    ok("which is configurable", "--timeout-graceful-shutdown 5" in calls(tmp, "uvicorn")[0], calls(tmp, "uvicorn"))


def wait_for(path: Path, seconds=10.0):
    t = time.time()
    while time.time() - t < seconds:
        if path.exists() and path.read_text().strip():
            return True
        time.sleep(0.05)
    return False


def t_signals():
    # SIGTERM while the API runs: forwarded, waited for, not restarted
    tmp = Path(tempfile.mkdtemp())
    env = make_env(tmp, [0], [3], uvicorn_hang=True)
    p = subprocess.Popen(["sh", str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    check("the API process is running", wait_for(tmp / "uvicorn.pid"), True)
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=15)
    check("a stop signal reaches the API process", (tmp / "uvicorn.events").read_text().strip() if (tmp / "uvicorn.events").exists() else "", "got-term")
    check("the script ends with the API's own status (0)", p.returncode, 0)
    check("and does not start the API again", len(calls(tmp, "uvicorn")), 1)

    # even when the API's status would normally trigger a retry (3), a stop is a stop
    tmp = Path(tempfile.mkdtemp())
    env = make_env(tmp, [0], [3], uvicorn_hang=True)
    (tmp / "bin" / "uvicorn").write_text((tmp / "bin" / "uvicorn").read_text().replace("exit 0", "exit 3", 1))
    p = subprocess.Popen(["sh", str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait_for(tmp / "uvicorn.pid")
    p.send_signal(signal.SIGTERM)
    p.communicate(timeout=15)
    check("a stop while the API would exit 3 is not retried", len(calls(tmp, "uvicorn")), 1)
    check("and the script ends with the API's own status at once, not after a retry pause (3)", p.returncode, 3)

    # SIGTERM during a retry pause: the script ends, the API is never started
    tmp = Path(tempfile.mkdtemp())
    env = make_env(tmp, [1], [0])
    env["BOOT_RETRY_PAUSE"] = "30"
    p = subprocess.Popen(["sh", str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    t = time.time()
    while not calls(tmp, "alembic") and time.time() - t < 10:
        time.sleep(0.05)
    time.sleep(0.5)
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(timeout=5)
        ended = True
    except subprocess.TimeoutExpired:
        p.kill()
        ended = False
    p.communicate()
    ok("a stop during a migration retry pause ends the script promptly", ended)
    check("and never starts the API", len(calls(tmp, "uvicorn")), 0)

    # SIGTERM while a migration is running: forwarded to it
    tmp = Path(tempfile.mkdtemp())
    env = make_env(tmp, [0], [0], alembic_hang=True)
    p = subprocess.Popen(["sh", str(SCRIPT)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait_for(tmp / "alembic.pid")
    p.send_signal(signal.SIGTERM)
    p.communicate(timeout=15)
    check("a stop during a migration reaches the migration", (tmp / "alembic.events").read_text().strip() if (tmp / "alembic.events").exists() else "", "got-term")
    check("and the API is not started afterwards", len(calls(tmp, "uvicorn")), 0)


def t_wiring():
    root = Path(__file__).resolve().parent.parent
    d = (root / "Dockerfile").read_text()
    ok("the Dockerfile runs the script", 'CMD ["sh", "/app/scripts/start.sh"]' in d, d[-200:])
    ok("and no longer the old one-liner", "alembic upgrade head && uvicorn" not in d)
    ok("scripts/ is copied into the image", "COPY scripts/ ./scripts/" in d)
    r = subprocess.run(["sh", "-n", str(SCRIPT)], capture_output=True, text=True)
    check("the script parses", r.returncode, 0)


def main():
    for title, fn in [("migrations", t_migrations), ("the API start-up", t_api), ("stop signals", t_signals), ("wiring", t_wiring)]:
        print(f"\n{title}")
        fn()
    print(f"\n{'ALL OK' if FAIL == 0 else str(FAIL) + ' FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
