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
from collections.abc import Iterator
from dataclasses import dataclass, field

COMMENT = re.compile(r"^(?P<indent>[ \t]*)<!--[ \t]*rehearse\b(?P<options>[^\n]*?)(?:\n(?P<body>.*?))?-->[ \t]*$", re.M | re.S)
FENCE = re.compile(
    r"\A\n*(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t]*(?:console|shell-session|sh-session|terminal)\b[^\n]*\n"
    r"(?P<body>.*?)^(?P=indent)(?P=fence)[ \t]*$",
    re.M | re.S,
)
OPTIONS = {"columns": int, "rows": int, "timeout": float, "setup": str, "ignore": str, "prompt": str}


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


@dataclass
class Example:
    line: int
    commands: list[Command]
    drawing: str | None
    options: dict
    span: tuple[int, int] | None
    """Where the console block is in the file. None if the commands are in the comment."""
    indent: str = ""

    @property
    def ignore(self) -> re.Pattern | None:
        return re.compile(self.options["ignore"]) if self.options.get("ignore") else None


def find(source: str) -> list[Example]:
    examples = []
    quoted = list(_blocks(source))
    for comment in COMMENT.finditer(source):
        if any(start <= comment.start() < end for start, end in quoted):
            continue  # an example of an example, like in the README of this program
        line = source.count("\n", 0, comment.start()) + 1
        drawing, options = _options(comment["options"], line)
        if comment["body"] is not None:
            commands, span, indent = parse(comment["body"], line), None, ""
            if not drawing:
                raise MarkdownError(line, "commands in a comment need a drawing: <!-- rehearse demo.svg")
        else:
            block = FENCE.match(source[comment.end() :])
            if not block:
                raise MarkdownError(line, "there is no console block below this comment")
            offset = comment.end()
            commands, indent = parse(block["body"], line, block["indent"]), block["indent"]
            span = (offset + block.start("body"), offset + block.end("body"))
        if not commands:
            raise MarkdownError(line, "there is no command, they start with $ and a space")
        examples.append(Example(line, commands, drawing, options, span, indent))
    return examples


def _blocks(source: str) -> Iterator[tuple[int, int]]:
    """Where the code blocks of the file begin and end."""
    at, start, fence = 0, 0, ""
    for line in source.splitlines(keepends=True):
        text = line.strip()
        if not fence:
            if opening := re.match(r"`{3,}(?=[^`]*$)|~{3,}", text):
                start, fence = at, opening[0]
        elif text.startswith(fence) and not text.strip(fence[0]):
            yield start, at + len(line)
            fence = ""
        at += len(line)
    if fence:
        yield start, at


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
        elif word.endswith(".svg") and not drawing:
            drawing = word
        else:
            known = ", ".join(OPTIONS)
            raise MarkdownError(line, f"{word} is neither a drawing (.svg) nor one of the options {known}")
    return drawing, options


def parse(body: str, line: int = 0, indent: str = "") -> list[Command]:
    commands: list[Command] = []
    for raw in body.splitlines():
        text = raw.removeprefix(indent).rstrip()
        if commands and not commands[-1].output and _unfinished(commands[-1].text):
            commands[-1].lines.append(text[2:] if text.startswith("> ") else text)
        elif text.startswith("$ ") or text == "$":
            commands.append(Command([text[2:]]))
        elif commands:
            commands[-1].output.append(text)
        elif text:
            raise MarkdownError(line, f"output without a command: {text}")
    for command in commands:
        while command.output and not command.output[-1]:
            command.output.pop()
            command.gap += 1
    return [c for c in commands if c.text]


def _unfinished(command: str) -> bool:
    if command.endswith("\\"):
        return True
    try:
        shlex.split(command, comments=True)
    except ValueError:
        return True
    return False


def write(commands: list[Command], indent: str = "") -> str:
    lines = []
    for i, command in enumerate(commands):
        first, *rest = command.lines
        lines += [f"$ {first}", *(f"> {r}" for r in rest), *command.output]
        lines += [""] * (command.gap if i < len(commands) - 1 else 0)
    return "".join(f"{indent}{text}".rstrip() + "\n" for text in lines)


def update(source: str, examples: list[Example]) -> str:
    """The file with the current output of every example."""
    for example in reversed(examples):
        if example.span:
            start, end = example.span
            source = source[:start] + write(example.commands, example.indent) + source[end:]
    return source
