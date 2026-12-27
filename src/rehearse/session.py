"""Runs commands one after the other in the same shell, on a real pseudo terminal."""

from __future__ import annotations

import contextlib
import fcntl
import os
import pty
import re
import select
import shlex
import signal
import struct
import subprocess
import termios
import time
from dataclasses import dataclass
from pathlib import Path

MARK = re.compile(r"\x1b\]7777;(\d+);(\d*)\x07")
"""Printed before and after every command, so that their output can be told apart. Terminals ignore it."""


class SessionError(Exception):
    pass


@dataclass(frozen=True)
class Result:
    command: str
    output: str
    """Everything the command printed, escape sequences included."""
    code: int


def run(
    commands: list[str],
    *,
    setup: str = "",
    columns: int = 80,
    timeout: float = 60,
    directory: Path | None = None,
) -> list[Result]:
    script = [setup]
    for i, command in enumerate(commands):
        script += [
            f"printf '\\033]7777;{i};\\007'",
            f"eval {shlex.quote(command)}",
            f"printf '\\033]7777;{i};%s\\007' $?",
        ]
    environment = os.environ | {
        "TERM": "xterm-256color",
        "COLUMNS": str(columns),
        "LINES": "50",
        "PAGER": "cat",
        "GIT_PAGER": "cat",
        "PYTHONUNBUFFERED": "1",
    }
    # these two would turn off the colours that people see in their own terminal
    environment.pop("NO_COLOR", None)
    environment.pop("CI", None)

    ours, theirs = pty.openpty()
    fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 50, columns, 0, 0))
    try:
        process = subprocess.Popen(
            ["bash", "--noprofile", "--norc", "-c", "\n".join(script)],
            stdin=subprocess.DEVNULL,
            stdout=theirs,
            stderr=theirs,
            cwd=directory,
            env=environment,
            start_new_session=True,
        )
    except FileNotFoundError:
        os.close(ours)
        raise SessionError("bash is not installed") from None
    finally:
        os.close(theirs)

    try:
        output = _read(ours, process, time.monotonic() + timeout)
    finally:
        os.close(ours)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()

    if output is None:
        raise SessionError(f"still running after {timeout:g} seconds. Does a command wait for input?")
    return _split(commands, output)


def _read(terminal: int, process: subprocess.Popen, until: float) -> str | None:
    data = b""
    while True:
        ready, _, _ = select.select([terminal], [], [], 0.05)
        if ready:
            try:
                chunk = os.read(terminal, 65536)
            except OSError:  # Linux reports the end of a pseudo terminal as an error
                chunk = b""
            if not chunk:
                break
            data += chunk
        elif process.poll() is not None:
            break  # a process in the background may keep the terminal open
        if time.monotonic() > until:
            return None
    return data.decode("utf-8", "replace")


def _split(commands: list[str], output: str) -> list[Result]:
    marks = list(MARK.finditer(output))
    results = []
    for i, command in enumerate(commands):
        mine = [m for m in marks if int(m[1]) == i]
        if len(mine) < 2:
            last = output[mine[0].end() if mine else 0 :].strip()
            raise SessionError(f"the shell ended during: {command}" + (f"\n{last}" if last else ""))
        results.append(Result(command, output[mine[0].end() : mine[1].start()], int(mine[1][2])))
    return results
