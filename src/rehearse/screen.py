"""A terminal without a window: text and escape sequences go in, a grid of styled characters comes out.

It understands what command line programs send to a normal screen: colours, carriage returns,
progress bars that redraw themselves. It is not made for programs that take over the whole
screen, like editors.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from functools import cache

Colour = int | str | None
"""0 to 15 is the palette of the theme, a string is a fixed colour like #ff8800."""


@dataclass(frozen=True, slots=True)
class Style:
    colour: Colour = None
    background: Colour = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    reverse: bool = False


PLAIN = Style()
BLANK = (" ", PLAIN)
WIDE = ("", PLAIN)
"""The second half of a character that is two cells wide."""

Cell = tuple[str, Style]

TOKEN = re.compile(
    r"\x1b\[(?P<params>[0-?]*)[ -/]*(?P<final>[@-~])"  # control sequence
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # title, link
    r"|\x1b[PX^_].*?\x1b\\"  # other strings
    r"|\x1b[ -/]+[0-~]|\x1b[0-~]"  # character sets, keypad modes
    r"|(?P<control>[\x00-\x1f\x7f])"
    r"|(?P<text>[^\x00-\x1f\x7f]+)",
    re.S,
)

FLAGS = {1: "bold", 2: "dim", 3: "italic", 4: "underline", 7: "reverse", 9: "strike"}
OFF = {22: ("bold", "dim"), 23: ("italic",), 24: ("underline",), 27: ("reverse",), 29: ("strike",)}


class Screen:
    def __init__(self, columns: int = 80) -> None:
        self.columns = columns
        self.rows: list[list[Cell]] = [[]]
        self.x = self.y = 0
        self.style = PLAIN
        self._saved = (0, 0)
        self._full = False  # the last column is taken, the next character starts a new row

    def feed(self, data: str) -> None:
        for token in TOKEN.finditer(data):
            if text := token["text"]:
                for character in text:
                    self._put(character)
            elif control := token["control"]:
                self._control(control)
            elif final := token["final"]:
                self._sequence(final, token["params"])

    @property
    def lines(self) -> list[list[Cell]]:
        """The rows without empty space at the end of rows and at the end of the screen."""
        rows = [_strip(row) for row in self.rows]
        while rows and not rows[-1]:
            rows.pop()
        return rows

    @property
    def text(self) -> list[str]:
        return ["".join(c for c, _ in row).rstrip() for row in self.lines]

    def _put(self, character: str) -> None:
        width = cells(character)
        if width == 0:
            return self._combine(character)
        if self._full or self.x + width > self.columns:
            self.x = 0
            self._down()
        row = self._row()
        row.extend([BLANK] * (self.x + width - len(row)))
        for i in range(self.x, self.x + width):
            self._split(row, i)
        row[self.x] = (character, self.style)
        if width == 2:
            row[self.x + 1] = WIDE
        self._full = self.x + width == self.columns
        self.x = min(self.x + width, self.columns - 1)
        return None

    def _combine(self, mark: str) -> None:
        """An accent joins the character before it."""
        row = self._row()
        at = self.x if self._full else self.x - 1
        while at > 0 and row[at] == WIDE:
            at -= 1
        if 0 <= at < len(row):
            character, style = row[at]
            row[at] = (character + mark, style)

    @staticmethod
    def _split(row: list[Cell], at: int) -> None:
        """Half a wide character cannot stay."""
        if row[at] == WIDE:
            row[at - 1] = BLANK
        elif at + 1 < len(row) and row[at + 1] == WIDE:
            row[at + 1] = BLANK

    def _row(self) -> list[Cell]:
        while len(self.rows) <= self.y:
            self.rows.append([])
        return self.rows[self.y]

    def _down(self) -> None:
        self.y += 1
        self._row()
        self._full = False

    def _move(self, x: int, y: int) -> None:
        self.x = max(0, min(x, self.columns - 1))
        self.y = max(0, y)
        self._row()
        self._full = False

    def _control(self, control: str) -> None:
        match control:
            case "\n" | "\v" | "\f":
                self._down()
            case "\r":
                self._move(0, self.y)
            case "\b":
                self._move(self.x - 1, self.y)
            case "\t":
                self._move((self.x // 8 + 1) * 8, self.y)

    def _sequence(self, final: str, params: str) -> None:
        if params[:1] in ("?", ">", "<", "="):
            return  # private modes: cursor visibility, bracketed paste
        numbers = [int(p) if p.isdigit() else 0 for p in params.replace(":", ";").split(";")]
        n = max(1, numbers[0])
        match final:
            case "m":
                self._paint(numbers)
            case "A":
                self._move(self.x, self.y - n)
            case "B":
                self._move(self.x, self.y + n)
            case "C":
                self._move(self.x + n, self.y)
            case "D":
                self._move(self.x - n, self.y)
            case "E":
                self._move(0, self.y + n)
            case "F":
                self._move(0, self.y - n)
            case "G":
                self._move(n - 1, self.y)
            case "d":
                self._move(self.x, n - 1)
            case "H" | "f":
                self._move(max(1, numbers[1]) - 1 if len(numbers) > 1 else 0, n - 1)
            case "K":
                self._erase_line(numbers[0])
            case "J":
                self._erase_screen(numbers[0])
            case "s":
                self._saved = (self.x, self.y)
            case "u":
                self._move(*self._saved)

    def _erase_line(self, mode: int) -> None:
        row = self._row()
        start = 0 if mode in (1, 2) else self.x
        end = self.x + 1 if mode == 1 else len(row)
        for i in range(start, min(end, len(row))):
            self._split(row, i)
            row[i] = BLANK

    def _erase_screen(self, mode: int) -> None:
        if mode == 0:
            self._erase_line(0)
            del self.rows[self.y + 1 :]
        elif mode == 1:
            self.rows[: self.y] = [[] for _ in range(self.y)]
            self._erase_line(1)
        else:
            self.rows = [[] for _ in range(self.y + 1)]

    def _paint(self, codes: list[int]) -> None:
        queue = iter(codes)
        for code in queue:
            match code:
                case 0:
                    self.style = PLAIN
                case _ if code in FLAGS:
                    self.style = replace(self.style, **{FLAGS[code]: True})
                case _ if code in OFF:
                    self.style = replace(self.style, **dict.fromkeys(OFF[code], False))
                case _ if 30 <= code <= 37:
                    self.style = replace(self.style, colour=code - 30)
                case _ if 90 <= code <= 97:
                    self.style = replace(self.style, colour=code - 82)
                case _ if 40 <= code <= 47:
                    self.style = replace(self.style, background=code - 40)
                case _ if 100 <= code <= 107:
                    self.style = replace(self.style, background=code - 92)
                case 39:
                    self.style = replace(self.style, colour=None)
                case 49:
                    self.style = replace(self.style, background=None)
                case 38 | 48:
                    colour = _extended(queue)
                    self.style = replace(self.style, **{"colour" if code == 38 else "background": colour})


def _extended(queue) -> Colour:
    """38;5;n is one of 256 colours, 38;2;r;g;b is any colour."""
    kind = next(queue, 0)
    if kind == 2:
        return "#" + "".join(f"{min(next(queue, 0), 255):02x}" for _ in range(3))
    if kind != 5:
        return None
    n = min(next(queue, 0), 255)
    if n < 16:
        return n
    if n >= 232:
        return "#" + f"{8 + (n - 232) * 10:02x}" * 3
    steps = (0, 95, 135, 175, 215, 255)
    n -= 16
    return "#" + "".join(f"{steps[i]:02x}" for i in (n // 36, n // 6 % 6, n % 6))


def _strip(row: list[Cell]) -> list[Cell]:
    end = len(row)
    while end and row[end - 1][0] == " " and not (row[end - 1][1].background is not None or row[end - 1][1].reverse):
        end -= 1
    return row[:end]


@cache
def cells(character: str) -> int:
    """How many columns a character takes."""
    if unicodedata.combining(character) or unicodedata.category(character) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1
