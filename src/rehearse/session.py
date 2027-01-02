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
import sys
import termios
import time
from dataclasses import dataclass
from pathlib import Path

MARK = re.compile(r"\x1b\]7777;(\d+);(\d*)\x07")
"""Printed before and after every command, so that their output can be told apart. Terminals ignore it."""


NAME = "rehearse-bash"
OURS = re.compile(rf"{NAME}(?:: (?:eval: )?line \d+)?")
"""bash puts its name and the line in front of its messages. The line is one of our script, not of the example."""


LIMIT = 2_000_000
"""Bytes that one command may print. A progress bar needs some, but nobody reads a megabyte in a README."""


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
    # without the first line, bash knows aliases only when somebody types
    script = ["shopt -s expand_aliases", setup, "__rehearse=0"]
    for i, command in enumerate(commands):
        script += [_mark(i, before=True), command if _correct(command) else f"eval {shlex.quote(command)}", _mark(i)]
    environment = os.environ | {
        "TERM": "xterm-256color",
        "COLUMNS": str(columns),
        "LINES": "50",
        "PAGER": "cat",
        "GIT_PAGER": "cat",
        "PYTHONUNBUFFERED": "1",
    }
    # The same colours on every machine: NO_COLOR, COLORTERM, LS_COLORS and all the others belong to
    # the terminal of whoever runs this. In a build many programs turn their colours off, and some
    # write notes for GitHub into their output.
    for name in list(environment):
        if "COLOR" in name or name in ("TERM_PROGRAM", "TERM_PROGRAM_VERSION", "CI", "GITHUB_ACTIONS"):
            del environment[name]
    # the same language and the same order of file names on every machine
    environment["LC_ALL"] = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"

    ours, theirs = pty.openpty()
    fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 50, columns, 0, 0))
    try:
        process = subprocess.Popen(
            ["bash", "--noprofile", "--norc", "-c", "\n".join(script), NAME],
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
        output = _read(ours, process, timeout, commands)
    finally:
        os.close(ours)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()

    return _split(commands, output)


def _mark(i: int, *, before: bool = False) -> str:
    """
    One line of the script that says where a command begins or ends. The example must not notice it:
    $? stays what it was, and set -x writes about it to where the errors of this line go.
    """
    if before:
        return f"{{ printf '\\033]7777;{i};\\007'; (exit $__rehearse) && :; }} 2>/dev/null"
    return f"{{ __rehearse=$?; printf '\\033]7777;{i};%s\\007' $__rehearse; }} 2>/dev/null"


def _correct(command: str) -> bool:
    """A mistake would end the whole script, so it goes through eval. That is not the rule, because set -x shows it."""
    try:
        check = subprocess.run(["bash", "-n", "-c", command], capture_output=True)
    except FileNotFoundError:
        return True  # without bash nothing runs anyway
    return not check.returncode and not check.stderr  # an open here-document is only a warning


def _read(terminal: int, process: subprocess.Popen, timeout: float, commands: list[str]) -> str:
    data, until = bytearray(), time.monotonic() + timeout
    start = 0  # of the output of the command that is running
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
            if (mark := data.rfind(b"\x1b]7777;", max(0, len(data) - len(chunk) - 6))) >= 0:
                until, start = time.monotonic() + timeout, mark  # the next command has its own time
            if len(data) - start > LIMIT:
                raise SessionError(f"{_running(data, commands)} printed more than {LIMIT // 1_000_000} MB. Does it ever end?")
        elif process.poll() is not None:
            break  # a process in the background may keep the terminal open
        if time.monotonic() > until:
            raise SessionError(f"{_running(data, commands)} is still running after {timeout:g} seconds. Does it wait for input?")
    return data.decode("utf-8", "replace")


def _running(data: bytearray, commands: list[str]) -> str:
    marks = MARK.findall(data.decode("utf-8", "replace"))
    return f"`{commands[int(marks[-1][0])]}`" if marks else "the setup"


def _split(commands: list[str], output: str) -> list[Result]:
    marks = list(MARK.finditer(output))
    results = []
    for i, command in enumerate(commands):
        mine = [m for m in marks if int(m[1]) == i]
        if len(mine) < 2:
            last = output[mine[0].end() if mine else 0 :].strip()
            raise SessionError(f"the shell ended during: {command}" + (f"\n{last}" if last else ""))
        text = output[mine[0].end() : mine[1].start()].replace(f"{_mark(i)}\r\n", "")  # set -v shows what bash reads
        text = OURS.sub("bash", text)
        results.append(Result(command, text, int(mine[1][2])))
    return results
