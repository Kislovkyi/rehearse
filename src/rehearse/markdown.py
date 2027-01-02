"""Finds the examples in a Markdown file and writes new output into them.

An example starts with a comment that nobody sees on the page:

    <!-- rehearse -->              the console block below it is run and updated
    <!-- rehearse demo.svg -->     and drawn as well
    <!-- rehearse demo.svg
    $ command                      only drawn, the commands stay in the comment
    -->
"""

from __future__ import annotations

import re
import shlex
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field

COMMENT = re.compile(r"^\ufeff?[ \t]*<!--[ \t]*rehearse\b(?P<options>[^\n]*?)(?:\n(?P<body>.*?))?-->[ \t]*\r?$", re.M | re.S)
"""Whatever this does not find is not run, and a check that runs nothing passes. So it is not strict
about a byte order mark and about line ends, which can be mixed in one file."""
LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")
"""By the rules of CommonMark. For str.splitlines a line also ends at U+2028 and seven other characters."""
LANGUAGES = {"console", "shell-session", "sh-session", "terminal"}
OPTIONS = {"columns": int, "rows": int, "timeout": float, "setup": str, "ignore": str, "prompt": str, "plays": int}
LIMITS = {"columns": (20, 500), "rows": (1, 500), "timeout": (0.1, 86_400), "plays": (1, 1000)}


class MarkdownError(Exception):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(message)
        self.line = line


@dataclass
class Command:
    lines: list[str]
    """As they are typed, a long command can have several."""
    output: list[str] = field(default_factory=list)
    gap: int = 0
    """Empty lines before the next command. They only make the block easier to read."""

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass(frozen=True)
class Block:
    """A fenced code block. The numbers are places in the file."""

    start: int
    body: int
    close: int
    """Where the closing line begins. The end of the file if there is none."""
    end: int
    indent: str
    fence: str
    language: str


@dataclass
class Example:
    line: int
    commands: list[Command]
    drawing: str | None
    options: dict
    block: Block | None
    """None if the commands are in the comment."""

    @property
    def ignore(self) -> re.Pattern | None:
        return re.compile(self.options["ignore"]) if self.options.get("ignore") else None


def lines(text: str) -> list[str]:
    return [line.rstrip("\r\n") for line in LINE.findall(text)]


def find(source: str) -> list[Example]:
    examples = []
    blocks = list(_blocks(source))
    for comment in COMMENT.finditer(source):
        if any(b.start <= comment.start() < b.end for b in blocks):
            continue  # an example of an example, like in the README of this program
        line = source.count("\n", 0, comment.start()) + 1
        drawing, options = _options(comment["options"], line)
        if comment["body"] is not None:
            if not drawing:
                raise MarkdownError(line, "commands in a comment need a drawing: <!-- rehearse demo.svg")
            block, commands = None, parse(comment["body"], line)
        else:
            block = next((b for b in blocks if b.start >= comment.end()), None)
            if not block or source[comment.end() : block.start].strip() or block.language not in LANGUAGES:
                raise MarkdownError(line, "there is no console block below this comment")
            commands = parse(source[block.body : block.close], line, block.indent)
        if not commands:
            raise MarkdownError(line, "there is no command, they start with $ and a space")
        examples.append(Example(line, commands, drawing, options, block))
    return examples


def _blocks(source: str) -> Iterator[Block]:
    """The fenced code blocks of the file, by the rules of CommonMark."""
    at, opening = 0, None
    for line in LINE.findall(source):
        text = line.strip()
        if opening is None:
            if match := re.match(r"(`{3,})([^`]*)$|(~{3,})(.*)$", text):
                fence, info = match[1] or match[3], (match[2] or match[4] or "").split()
                indent = line[: len(line) - len(line.lstrip(" \t"))]
                opening = Block(at, at + len(line), 0, 0, indent, fence, info[0].lower() if info else "")
        elif text.startswith(opening.fence) and not text.strip(opening.fence[0]):
            yield _close(opening, at, at + len(line))
            opening = None
        at += len(line)
    if opening:
        yield _close(opening, at, at)


def _close(block: Block, close: int, end: int) -> Block:
    return Block(block.start, block.body, close, end, block.indent, block.fence, block.language)


def _options(text: str, line: int) -> tuple[str | None, dict]:
    drawing, options = None, {}
    try:
        words = shlex.split(text)
    except ValueError as error:
        raise MarkdownError(line, f"{error} in the comment") from None
    for word in words:
        name, equals, value = word.partition("=")
        if equals and name in OPTIONS:
            try:
                options[name] = OPTIONS[name](value)
                if name == "ignore":
                    re.compile(value)
            except (ValueError, re.error) as error:
                raise MarkdownError(line, f"{name}: {error}") from None
            low, high = LIMITS.get(name, (None, None))
            if low is not None and not low <= options[name] <= high:
                raise MarkdownError(line, f"{name} has to be between {low} and {high}")
        elif word.endswith(".svg") and not drawing:
            drawing = word
        else:
            known = ", ".join(OPTIONS)
            raise MarkdownError(line, f"{word} is neither a drawing (.svg) nor one of the options {known}")
    return drawing, options


def parse(body: str, line: int = 0, indent: str = "") -> list[Command]:
    commands: list[Command] = []
    typing = False  # the command goes on in the next line
    for raw in lines(body):
        text = raw.removeprefix(indent).rstrip()
        if typing:
            commands[-1].lines.append(text[2:] if text.startswith("> ") else "" if text == ">" else text)
            typing = unfinished(commands[-1].text)
        elif text.startswith("$ "):
            commands.append(Command([text[2:]]))
            typing = unfinished(text[2:])
        elif commands:
            commands[-1].output.append(text)
        elif text:
            raise MarkdownError(line, f"output without a command: {text}")
    if typing:
        raise MarkdownError(line, f"this command is not complete: {commands[-1].lines[0]}")
    for command in commands:
        while command.output and not command.output[-1]:
            command.output.pop()
            command.gap += 1
    return commands


def unfinished(command: str) -> bool:
    """Whether the shell would ask for another line: an open quote, a loop, a here-document."""
    if re.search(r"(?<!\\)(?:\\\\)*\\$", command):
        return True
    try:
        errors = _syntax_errors(command)
        if "unexpected end of file" in errors or "unexpected EOF" in errors:
            return True
        # An open here-document swallows whatever comes next, even a mistake. New versions of bash
        # warn about it, but the one on every Mac is from 2007.
        return not errors.startswith("bash:") and not _syntax_errors(f"{command}\n)")
    except OSError:  # no bash, like in a browser: at least the quotes
        try:
            shlex.split(command, comments=True)
        except ValueError:
            return True
        return False


def _syntax_errors(script: str) -> str:
    check = subprocess.run(["bash", "-n", "-c", script], capture_output=True, text=True, env={"LC_ALL": "C"})
    return check.stderr if check.returncode else ""


def write(commands: list[Command], indent: str = "") -> str:
    lines = []
    for i, command in enumerate(commands):
        first, *rest = command.lines
        lines += [f"$ {first}", *(f"> {r}" for r in rest), *command.output]
        lines += [""] * (command.gap if i < len(commands) - 1 else 0)
    return "".join(f"{indent}{text}".rstrip() + "\n" for text in lines)


def update(source: str, examples: list[Example]) -> str:
    """The file with the current output of every example. Nothing else in it changes."""
    new = source
    for example in reversed(examples):
        if block := example.block:
            body = write(example.commands, block.indent)
            opening, closing = new[block.start : block.body], new[block.close : block.end]
            if longer := _longer_fence(body, block.fence):
                opening = opening.replace(block.fence, longer, 1)
                closing = closing.replace(closing.strip(), longer, 1)
            if opening.endswith("\r\n"):
                body = body.replace("\n", "\r\n")
            new = new[: block.start] + opening + body + closing + new[block.end :]
    _verify(new, examples)
    return new


def _longer_fence(body: str, fence: str) -> str | None:
    """Output can contain a code block itself. Then the one around it needs a longer fence."""
    mark = fence[0]
    runs = [len(m[1]) for m in re.finditer(rf"^[ \t]*({re.escape(mark)}{{3,}})[ \t]*$", body, re.M)]
    return mark * (max(runs) + 1) if runs and max(runs) >= len(fence) else None


def _verify(new: str, examples: list[Example]) -> None:
    """
    The file is read again before it is saved. The next run executes what looks like a command in
    there, so output that looks like one must never get into it.
    """
    try:
        again = find(new)
    except MarkdownError:
        again = []
    for before, after in zip(examples, again, strict=False):
        if [c.text for c in before.commands] != [c.text for c in after.commands]:
            break
    else:
        if len(examples) == len(again):
            return
        before = examples[0]
    raise MarkdownError(
        before.line,
        "the output has a line that starts with $ and would be run as a command next time. Nothing was changed. "
        "Put the commands into the comment and use a drawing instead",
    )
