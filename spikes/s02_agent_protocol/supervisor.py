"""S02 spike: Managed-mode supervisor. Spawns a worker in its own process group, logs to a file (not SQLite),
and preempts with SIGTERM -> grace -> SIGKILL of the whole group."""
from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path


class ManagedSupervisor:
    def start(self, argv: list[str], cwd: Path, log_path: Path) -> subprocess.Popen:
        logf = open(log_path, "ab")
        proc = subprocess.Popen(argv, cwd=cwd, stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)
        proc._adh_logf = logf  # type: ignore[attr-defined]
        return proc

    def preempt(self, proc: subprocess.Popen, grace_s: float = 1.0) -> dict:
        try:
            if proc.poll() is not None:
                return {"escalated": False, "returncode": proc.returncode, "already_exited": True}
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(grace_s)
                escalated = False
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                escalated = True
            return {"escalated": escalated, "returncode": proc.returncode, "already_exited": False}
        finally:
            logf = getattr(proc, "_adh_logf", None)
            if logf:
                logf.close()


def pid_alive(pid: int) -> bool:
    """True when the pid exists and is not a zombie."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            state = f.read().rsplit(")", 1)[1].split()[0]
        return state != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False
