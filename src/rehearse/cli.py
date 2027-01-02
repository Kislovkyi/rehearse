from __future__ import annotations

import argparse
import difflib
import re
import sys
from html import unescape
from pathlib import Path

from . import __version__
from .drawing import Scene, draw
from .markdown import Command, Example, MarkdownError, find, update, write
from .screen import Screen
from .session import SessionError, run

DESCRIPTION = """\
Runs the terminal examples in your README again, writes the current output into them and draws them.

Put <!-- rehearse --> above a console block to have it run, or <!-- rehearse demo.svg --> to have it
drawn as well. Commands in other blocks are never run."""


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rehearse", description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "files", nargs="*", type=Path, default=[Path("README.md")], help="Markdown files, README.md if you name none"
    )
    parser.add_argument("--check", action="store_true", help="change nothing, fail if an example is out of date")
    parser.add_argument("--version", action="version", version=f"rehearse {__version__}")
    options = parser.parse_args(arguments)

    status = 0
    for path in options.files:
        try:
            outdated = rehearse(path, check=options.check)
        except MarkdownError as error:
            print(f"{path}:{error.line}: {error}", file=sys.stderr)
            return 2
        except (SessionError, OSError, UnicodeDecodeError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            return 2
        if outdated and options.check:
            status = 1
    if status:
        say("Run rehearse to update what has changed.", "1")
    return status


def rehearse(path: Path, *, check: bool) -> bool:
    """Runs every example of a file. Returns whether anything was out of date."""
    original = path.read_bytes().decode("utf-8")
    # work on plain line ends, and give every file back the ones it had
    windows = "\r\n" in original and original.count("\r\n") == original.count("\n")
    source = original.replace("\r\n", "\n") if windows else original
    examples = find(source)
    if not examples:
        print(f"{path}: no examples. Put <!-- rehearse --> above a console block.")
        return False
    outdated = False
    drawings: dict[Path, str] = {}
    for example in examples:
        try:
            outdated |= play(example, path, drawings, check=check)
        except SessionError as error:
            # the terminal may already say that an example before this one is updated
            undone = "\nNothing was changed." if outdated and not check else ""
            raise SessionError(f"line {example.line}: {error}{undone}") from None
    if not check:
        new = update(source, examples)
        # Not before this line: the text and its drawings belong together, so all of them are written or none.
        for target, drawing in drawings.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(drawing, encoding="utf-8")
        if new != source:
            path.write_bytes((new.replace("\n", "\r\n") if windows else new).encode("utf-8"))
    return outdated


def play(example: Example, path: Path, drawings: dict[Path, str], *, check: bool) -> bool:
    """Runs one example and says what is new. Drawings that have to be written are added to the others."""
    columns = example.options.get("columns", 80)
    results = run(
        [c.text for c in example.commands],
        setup=example.options.get("setup", ""),
        columns=columns,
        timeout=example.options.get("timeout", 60),
        directory=path.resolve().parent,
    )
    fresh, scenes = [], []
    for command, result in zip(example.commands, results, strict=True):
        screen = Screen(columns)
        screen.feed(result.output)
        fresh.append(Command(command.lines, screen.text, command.gap))
        scenes.append(Scene(command.lines, screen.lines))
        if result.code == 127:
            say(f"{path}:{example.line}: {command.lines[0]}: command not found", "33")

    before, after = write(example.commands), write(fresh)
    changed = False
    if example.block and not same(before, after, example.ignore):
        changed = True
        report(path, example, before, after, check)
        example.commands = fresh

    if example.drawing:
        target = path.parent / example.drawing
        old = target.read_text(encoding="utf-8") if target.exists() else ""
        transcript = write(fresh).rstrip()
        settings = {name: example.options[name] for name in ("rows", "prompt", "plays") if name in example.options}
        new = draw(scenes, columns=columns, transcript=transcript, ignore=example.ignore, **settings)
        news = ""
        if not same(recorded(old), transcript, example.ignore):
            if example.block:
                news = "is out of date" if check else "drawn"
            else:
                report(path, example, recorded(old) + "\n" if old else "", transcript + "\n", check)
                changed = True
        elif fingerprint(old) not in (None, fingerprint(new)):  # older drawings have none
            news = "shows other colours or options" if check else "drawn again, the colours or options are new"
        if news:
            if not changed:
                say(f"{path}:{example.line}: {example.drawing} {news}", "31" if check else "32")
            changed = True
        if changed or not fingerprint(old) or (old != new and not example.ignore):
            drawings[target] = new

    if not changed:
        count = len(example.commands)
        say(f"{path}:{example.line}: {count} {'command' if count == 1 else 'commands'}, as before", "2")
    return changed


def recorded(drawing: str) -> str:
    """The session that a drawing shows. It is in there as text, also for screen readers."""
    description = re.search(r"<desc[^>]*>(.*?)</desc>", drawing, re.S)
    return unescape(description[1]) if description else ""


def fingerprint(drawing: str) -> str | None:
    """What stands for everything that a drawing shows, see drawing.py."""
    shows = re.search(r'<svg[^>]* data-shows="(\w+)"', drawing)
    return shows[1] if shows else None


def same(before: str, after: str, ignore: re.Pattern | None) -> bool:
    if ignore:
        before, after = ignore.sub("", before), ignore.sub("", after)
    return before.rstrip() == after.rstrip()


def report(path: Path, example: Example, before: str, after: str, check: bool) -> None:
    say(f"{path}:{example.line}: " + ("out of date" if check else "updated"), "31" if check else "32")
    difference = difflib.unified_diff(before.splitlines(), after.splitlines(), n=1, lineterm="")
    for i, line in enumerate(list(difference)[2:]):
        if not line.startswith("@"):
            say(f"  {line}".rstrip(), {"-": "31", "+": "32"}.get(line[0]))
        elif i:
            say("  …", "2")


def say(text: str, colour: str | None = None) -> None:
    print(f"\033[{colour}m{text}\033[0m" if colour and sys.stdout.isatty() else text)
