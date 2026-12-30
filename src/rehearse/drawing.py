"""Draws a session as an animated SVG: one small file, sharp at any size, for light and dark pages.

There are no frames and there is no script. Every line of the session is in the file once, and CSS
animations decide when it can be seen. Without animations the finished session is shown.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from itertools import groupby
from xml.sax import saxutils

from .screen import PLAIN, WIDE, Cell, Style, cells

FONT = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono','DejaVu Sans Mono',monospace"
SIZE = 14
WIDTH = 8.4
"""Of a character. The text is stretched to it, so columns line up in whatever font the reader has."""
HEIGHT = 21
PADDING = 18

# black, red, green, yellow, blue, magenta, cyan, white, then the same in bright
LIGHT = {
    "background": "#f6f7f9",
    "text": "#1f2430",
    "quiet": "#8b93a3",
    "palette": "#1f2430 #c4302b #2c7d32 #97650a #2560c8 #9b3aa8 #0f7c85 #717886 "
    "#5b6272 #dc4a42 #3c9a43 #b57d12 #3f7be0 #b655c2 #1b97a1 #a2a9b6",
}
DARK = {
    "background": "#1a1d24",
    "text": "#e4e7ee",
    "quiet": "#747d90",
    "palette": "#3b4150 #f2716b #7ccb7f #e3b35a #7aa8f7 #d88be3 #62c8d1 #c6cbd6 "
    "#747d90 #ff928c #9adf9c #f2cb7e #9cc0ff #e8abf0 #8adfe7 #ffffff",
}

ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
"""These characters cannot be in an XML file at all, not even escaped."""

TYPING = 0.055  # seconds for a character
START = 0.7
THINKING = 0.45  # between the last key and the first line of output
LINE = 0.045  # between two lines of output
END = 6.0


@dataclass(frozen=True)
class Scene:
    """A command as it is typed and what it answers."""

    lines: list[str]
    output: list[list[Cell]]


def draw(
    scenes: list[Scene],
    *,
    columns: int,
    rows: int | None = None,
    prompt: str = "$",
    plays: int | None = None,
    transcript: str = "",
    ignore: re.Pattern | None = None,
) -> str:
    fingerprint = _fingerprint(scenes, [columns, rows, prompt, plays], ignore)
    return _Drawing(columns, rows, prompt, plays).draw(scenes, transcript, fingerprint)


def _fingerprint(scenes: list[Scene], options: list, ignore: re.Pattern | None) -> str:
    """
    Stands for everything that the drawing shows, colours included, without what the example ignores.
    It does not depend on how things are drawn, so a new version of rehearse makes no drawing outdated.
    """
    text: list[str] = []
    styles: list[Style] = []  # one for every character of the text
    for scene in scenes:
        typed = [(f"{'>' if i else '$'} {line}", PLAIN) for i, line in enumerate(scene.lines)]
        for row in [*([line] for line in typed), *scene.output]:
            for characters, style in [*row, ("\n", PLAIN)]:
                text.append(characters)
                styles += [style] * len(characters)
    whole = "".join(text)
    kept = [True] * len(whole)
    for match in ignore.finditer(whole) if ignore else ():
        kept[match.start() : match.end()] = [False] * len(match[0])
    seen = [(style, character) for style, character, keep in zip(styles, whole, kept, strict=True) if keep]
    look = [
        # only what is set, so that a style can get more fields one day
        [{name: value for name, value in asdict(style).items() if value not in (None, False)}, "".join(c for _, c in run)]
        for style, run in groupby(seen, key=lambda pair: pair[0])
    ]
    return hashlib.sha256(json.dumps([options, look], sort_keys=True).encode()).hexdigest()[:16]


def escape(text: str) -> str:
    return saxutils.escape(ILLEGAL.sub("\ufffd", text))


def typed(line: str) -> list[Cell]:
    row: list[Cell] = []
    for character in line.expandtabs(4):
        width = cells(character)
        if width == 0 and row:
            at = -1 if row[-1] != WIDE else -2
            row[at] = (row[at][0] + character, Style())
        else:
            row += [(character, Style()), WIDE][: max(width, 1)]
    return row


class _Drawing:
    def __init__(self, columns: int, rows: int | None, prompt: str, plays: int | None) -> None:
        self.columns, self.rows, self.prompt = columns, rows, prompt
        self.plays = f"{plays} forwards" if plays else "infinite"
        self.body: list[str] = []
        self.moments: dict[tuple, str] = {}
        """Keyframes by what they do, so that lines that appear together share them."""
        self.rules: list[tuple[str, str]] = []
        self.colours: set[str] = set()
        self.clock = START
        self.y = 0
        self.scrolls: list[tuple[float, int]] = []

    def draw(self, scenes: list[Scene], transcript: str, fingerprint: str) -> str:
        for scene in scenes:
            for i, line in enumerate(scene.lines):
                prompt = f"{self.prompt if i == 0 else '>'} "
                # what does not fit goes on in the next row, without a prompt
                room, rest = self.columns - len(prompt), typed(line)
                pause = 0.5 if self.y else 0
                while rest or prompt:
                    end = room - 1 if rest[room : room + 1] == [WIDE] else room
                    self._type(prompt, rest[:end], pause)
                    rest, room, prompt, pause = rest[end:], self.columns, "", 0
            self.clock += THINKING
            for j, row in enumerate(scene.output):
                self._line(self._row(row), self.clock + min(j * LINE, 1.2))
            self.clock += min(len(scene.output) * LINE, 1.2) + (0.9 + min(len(scene.output) * 0.14, 3))
        self._rest()
        return self._file(transcript, fingerprint)

    # ── what happens ──────────────────────────────────────────────────────────────────

    def _line(self, content: str, when: float) -> None:
        """A line that is there from one moment on."""
        self._scroll(when)
        self.body.append(f'<g class="{self._from(when)}" transform="translate(0 {self.y * HEIGHT})">{content}</g>')
        self.y += 1

    def _type(self, prompt: str, cells: list[Cell], pause: float = 0) -> None:
        """A cover with a cursor at its edge slides off the command, one character after the other."""
        appears = self.clock if self.y else 0
        start = self.clock + pause
        end = start + len(cells) * TYPING
        slide, blink = self._slide(start, end, len(cells)), self._between(appears, end + THINKING * 0.6)
        x = PADDING + len(prompt) * WIDTH
        cover = (
            f'<g class="{slide}"><path class="k" d="M{x:g} 0h{(self.columns + 4) * WIDTH:g}v{HEIGHT}H{x:g}z"/>'
            f'<path class="c {blink}" d="M{x:g} 2h{WIDTH}v{HEIGHT - 4}H{x:g}z"/></g>'
        )
        self._line(self._prompt(prompt) + self._row(cells, len(prompt)) + (cover if cells else ""), appears)
        self.clock = end

    def _rest(self) -> None:
        x = PADDING + (len(self.prompt) + 1) * WIDTH
        cursor = f'<path class="c b" d="M{x:g} 2h{WIDTH}v{HEIGHT - 4}H{x:g}z"/>'
        self._line(self._prompt(self.prompt) + cursor, self.clock)
        self.clock += END

    def _scroll(self, when: float) -> None:
        if self.rows and self.y >= self.rows:
            self.scrolls.append((when, self.y - self.rows + 1))

    # ── when it happens ───────────────────────────────────────────────────────────────

    def _name(self, key: tuple) -> str:
        return self.moments.setdefault(key, f"a{len(self.moments)}")

    def _from(self, when: float) -> str:
        return self._name(("from", round(when, 2))) if when else ""

    def _between(self, start: float, end: float) -> str:
        return self._name(("between", round(start, 2), round(end, 2)))

    def _slide(self, start: float, end: float, steps: int) -> str:
        return self._name(("slide", round(start, 2), round(end, 2), steps))

    def _keyframes(self) -> str:
        def at(seconds: float) -> str:
            return f"{seconds / self.clock * 100:.3f}".rstrip("0").rstrip(".") + "%"

        css = []
        for key, name in self.moments.items():
            match key:
                case ("from", when):
                    css.append(f"@keyframes {name}{{0%{{opacity:0}}{at(when)}{{opacity:1}}}}")
                    timing = "step-end"
                case ("between", start, end):
                    shown = "0%{opacity:0}" if start else ""
                    css.append(f"@keyframes {name}{{{shown}{at(start)}{{opacity:1}}{at(end)},to{{opacity:0}}}}")
                    timing = "step-end"
                case ("slide", start, end, steps):
                    distance = f"{steps * WIDTH:g}px"
                    css.append(
                        f"@keyframes {name}{{0%{{transform:none;animation-timing-function:step-end}}"
                        f"{at(start)}{{transform:none;animation-timing-function:steps({steps})}}"
                        f"{at(end)},to{{transform:translateX({distance})}}}}"
                    )
                    css.append(f".{name}{{transform:translateX({distance})}}")
                    timing = "linear"
            css.append(f".{name}{{animation:{name} {self.clock:.2f}s {timing} {self.plays}}}")
        if self.scrolls:
            last = {when: by for when, by in self.scrolls}
            css.append(
                "@keyframes up{0%{transform:none}"
                + "".join(f"{at(when)}{{transform:translateY({-by * HEIGHT}px)}}" for when, by in last.items())
                + "}"
            )
            final = -self.scrolls[-1][1] * HEIGHT
            css.append(f".up{{transform:translateY({final}px);animation:up {self.clock:.2f}s step-end {self.plays}}}")
        return "\n".join(css)

    # ── how it looks ──────────────────────────────────────────────────────────────────

    def _prompt(self, prompt: str) -> str:
        return f'<text class="q" x="{PADDING}" y="{SIZE + 1}">{escape(prompt.rstrip())}</text>' if prompt else ""

    def _row(self, cells: list[Cell], indent: int = 0) -> str:
        """Neighbours that look the same become one piece of text."""
        parts, at = [], 0
        while at < len(cells):
            end = at + 1
            while end < len(cells) and (cells[end] == WIDE or cells[end][1] == cells[at][1]):
                end += 1
            text = "".join(c for c, _ in cells[at:end])
            parts.append(self._piece(text, end - at, indent + at, cells[at][1]))
            at = end
        return "".join(parts)

    def _piece(self, text: str, cells: int, column: int, style: Style) -> str:
        colour, background = style.colour, style.background
        if style.reverse:
            colour, background = ("back" if background is None else background), ("text" if colour is None else colour)
        if style.bold and isinstance(colour, int) and colour < 8:
            colour += 8
        out = ""
        x, width = PADDING + column * WIDTH, cells * WIDTH
        if background is not None:
            out += f'<path {self._fill(background)} d="M{x:g} 0h{width:g}v{HEIGHT}H{x:g}z"/>'
        stripped = text.lstrip(" ")
        lead = len(text) - len(stripped)
        text, x, width = stripped.rstrip(" "), x + lead * WIDTH, width - (len(text) - len(text.strip(" "))) * WIDTH
        if not text:
            return out
        classes = [
            name
            for name, on in (
                ("w", style.bold),
                ("d", style.dim),
                ("i", style.italic),
                ("u", style.underline),
                ("s", style.strike),
            )
            if on
        ]
        fill = self._fill(colour, classes) if colour is not None or classes else ""
        length = f' textLength="{width:g}"' if cells > 1 else ""
        return out + f'<text{" " + fill if fill else ""} x="{x:g}" y="{SIZE + 1}"{length}>{escape(text)}</text>'

    def _fill(self, colour, classes: list[str] | None = None) -> str:
        names = list(classes or [])
        style = ""
        if isinstance(colour, int):
            names.append(f"p{colour}")
            self.colours.add(f"p{colour}")
        elif colour == "back":
            names.append("k")
        elif colour == "text":
            names.append("t")
        elif colour:
            style = f' style="fill:{colour}"'  # an attribute would lose against the rule for all text
        return (f'class="{" ".join(names)}"' if names else "") + style

    def _file(self, transcript: str, fingerprint: str) -> str:
        shown = min(self.y, self.rows or self.y)
        width = round(self.columns * WIDTH + 2 * PADDING)
        height = shown * HEIGHT + 2 * PADDING - 4
        moving = "\n".join(self.body)
        if self.scrolls:
            moving = (
                f'<svg x="0" y="{PADDING - 2}" width="{width}" height="{shown * HEIGHT}"><g class="up">\n{moving}\n</g></svg>'
            )
        else:
            moving = f'<g transform="translate(0 {PADDING - 2})">\n{moving}\n</g>'
        size = f'viewBox="0 0 {width} {height}" width="{width}" height="{height}"'
        return f"""<svg xmlns="http://www.w3.org/2000/svg" {size} role="img" data-shows="{fingerprint}">
<title>{escape(transcript.partition(chr(10))[0]) or "Terminal session"}</title>
<desc xml:space="preserve">{escape(transcript)}</desc>
<style>
text{{font:{SIZE}px {FONT};fill:var(--t);white-space:pre}}
{self._theme(LIGHT)}
@media(prefers-color-scheme:dark){{{self._theme(DARK)}}}
.k{{fill:var(--k)}}.t{{fill:var(--t)}}.q{{fill:var(--q)}}.c{{fill:var(--t)}}
.w{{font-weight:700}}.d{{opacity:.6}}.i{{font-style:italic}}.u{{text-decoration:underline}}.s{{text-decoration:line-through}}
{"".join(f".{c}{{fill:var(--{c})}}" for c in sorted(self.colours, key=lambda c: int(c[1:])))}
@keyframes b{{50%{{opacity:0}}}}
.b{{animation:b 1.1s step-end infinite}}
{self._keyframes()}
{self._still()}
</style>
<rect class="k" width="{width}" height="{height}" rx="10"/>
{moving}
</svg>
"""

    def _theme(self, theme: dict) -> str:
        palette = theme["palette"].split()
        used = "".join(f"--p{i}:{palette[i]};" for i in range(16) if f"p{i}" in self.colours)
        return f"svg{{--k:{theme['background']};--t:{theme['text']};--q:{theme['quiet']};{used}}}"

    def _still(self) -> str:
        """For readers who prefer no motion: the finished session."""
        cursors = "".join(f".{name}{{opacity:0}}" for key, name in self.moments.items() if key[0] == "between")
        return f"@media(prefers-reduced-motion:reduce){{*{{animation:none!important}}{cursors}}}"
