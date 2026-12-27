"""A terminal without a window: text and escape sequences go in, a grid of styled characters comes out.

It understands what command line programs send to a normal screen: colours, carriage returns,
progress bars that redraw themselves, menus that move up and draw over what was there. The window
has a height like in a real terminal, and what scrolls out at the top is kept.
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
    r"|\x1b[ -/]+[0-~]"  # character sets
    r"|\x1b(?P<escape>[0-~])"
    r"|(?P<control>[\x00-\x1f\x7f])"
    r"|(?P<text>[^\x00-\x1f\x7f]+)",
    re.S,
)

FLAGS = {1: "bold", 2: "dim", 3: "italic", 4: "underline", 7: "reverse", 9: "strike", 21: "underline"}
OFF = {22: ("bold", "dim"), 23: ("italic",), 24: ("underline",), 27: ("reverse",), 29: ("strike",)}


class Screen:
    def __init__(self, columns: int = 80, height: int = 50) -> None:
        self.columns, self.height = columns, height
        self.rows: list[list[Cell]] = [[]]
        self.top = 0
        """The first row in the window. The rows above it have been scrolled out and cannot change."""
        self.x = self.y = 0
        self.style = PLAIN
        self._saved = (0, 0, PLAIN)
        self._main: tuple | None = None  # what waits behind a program that uses the whole screen
        self._full = False  # the last column is taken, the next character starts a new row
        self._last = " "

    def feed(self, data: str) -> None:
        for token in TOKEN.finditer(data):
            if text := token["text"]:
                for character in text:
                    self._put(character)
            elif control := token["control"]:
                self._control(control)
            elif final := token["final"]:
                self._sequence(final, token["params"])
            elif escape := token["escape"]:
                self._escape(escape)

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
        if "\x80" <= character <= "\x9f":
            return None  # control characters as well, from a time before UTF-8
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
        self._last = character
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
        self.top = max(self.top, self.y - self.height + 1)
        self._row()
        self._full = False

    def _up(self) -> None:
        if self.y == self.top:
            self._insert_rows(1)
        else:
            self.y -= 1
        self._full = False

    def _move(self, x: int, y: int) -> None:
        self.x = max(0, min(x, self.columns - 1))
        self.y = max(self.top, min(y, self.top + self.height - 1))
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

    def _escape(self, escape: str) -> None:
        match escape:
            case "7":
                self._saved = (self.x, self.y - self.top, self.style)
            case "8":
                x, y, self.style = self._saved
                self._move(x, self.top + y)
            case "D":
                self._down()
            case "E":
                self._down()
                self._move(0, self.y)
            case "M":
                self._up()
            case "c":
                self.__init__(self.columns, self.height)

    def _sequence(self, final: str, params: str) -> None:
        if params[:1] == "?":
            return self._mode(params[1:].split(";"), final)
        if params[:1] in (">", "<", "="):
            return None  # questions about the terminal
        numbers = [_number(p) for p in params.split(";")]
        n = max(1, numbers[0])
        match final:
            case "m":
                self._paint(params)
            case "A":
                self._move(self.x, self.y - n)
            case "B" | "e":
                self._move(self.x, self.y + n)
            case "C" | "a":
                self._move(self.x + n, self.y)
            case "D":
                self._move(self.x - n, self.y)
            case "E":
                self._move(0, self.y + n)
            case "F":
                self._move(0, self.y - n)
            case "G" | "`":
                self._move(n - 1, self.y)
            case "I":
                self._move((self.x // 8 + n) * 8, self.y)
            case "Z":
                self._move(((self.x + 7) // 8 - n) * 8, self.y)
            case "d":
                self._move(self.x, self.top + n - 1)
            case "H" | "f":
                self._move(max(1, numbers[1]) - 1 if len(numbers) > 1 else 0, self.top + n - 1)
            case "K":
                self._erase_line(numbers[0])
            case "J":
                self._erase_screen(numbers[0])
            case "X":
                self._erase(self.x, self.x + n)
            case "@":
                self._insert(n)
            case "P":
                self._delete(n)
            case "L":
                self._insert_rows(n)
                self._move(0, self.y)
            case "M":
                self._delete_rows(n)
                self._move(0, self.y)
            case "b":
                for _ in range(min(n, self.columns * self.height)):
                    self._put(self._last)
            case "s":
                self._escape("7")
            case "u":
                self._escape("8")
        return None

    def _mode(self, modes: list[str], final: str) -> None:
        """Programs like less get a screen of their own. When they end, it is gone and the old one is back."""
        if not {"47", "1047", "1049"} & set(modes):
            return
        if final == "h" and not self._main:
            self._main = (self.rows, self.top, self.x, self.y, self.style)
            self.rows, self.top, self.y = [[] for _ in range(self.y - self.top + 1)], 0, self.y - self.top
        elif final == "l" and self._main:
            self.rows, self.top, self.x, self.y, self.style = self._main
            self._main = None
        self._full = False

    @property
    def _blank(self) -> Cell:
        """Erased cells keep the background that is set, that is how programs paint a whole line."""
        return (" ", Style(background=self.style.background)) if self.style.background is not None else BLANK

    def _erase(self, start: int, end: int) -> None:
        row, end = self._row(), min(end, self.columns)
        if self.style.background is not None:
            row.extend([BLANK] * (end - len(row)))
        for i in range(start, min(end, len(row))):
            self._split(row, i)
            row[i] = self._blank
        self._full = False

    def _erase_line(self, mode: int) -> None:
        self._erase(0 if mode in (1, 2) else self.x, self.x + 1 if mode == 1 else self.columns)

    def _erase_screen(self, mode: int) -> None:
        if mode == 3:  # what has been scrolled out
            del self.rows[: self.top]
            self.y -= self.top
            self.top = 0
            return
        here, below = self.y, self.top + self.height - self.y - 1
        self._erase_line(mode)
        if mode in (1, 2):
            self.rows[self.top : here] = [self._empty() for _ in range(here - self.top)]
        if mode != 1:
            self.rows[here + 1 :] = [self._empty() for _ in range(below)] if self._empty() else []

    def _empty(self) -> list[Cell]:
        return [self._blank] * self.columns if self.style.background is not None else []

    def _insert(self, n: int) -> None:
        row = self._row()
        if self.x < len(row):
            if row[self.x] == WIDE:
                self._split(row, self.x)
                row[self.x] = BLANK
            row[self.x : self.x] = [self._blank] * min(n, self.columns)
            self._cut(row)
        self._full = False

    def _delete(self, n: int) -> None:
        row = self._row()
        for edge in (self.x, self.x + n):
            if edge < len(row) and row[edge] == WIDE:
                row[edge - 1] = row[edge] = BLANK
        del row[self.x : self.x + n]
        self._full = False

    def _cut(self, row: list[Cell]) -> None:
        """What has been pushed over the edge is gone."""
        if len(row) > self.columns and row[self.columns] == WIDE:
            row[self.columns - 1] = BLANK
        del row[self.columns :]

    def _insert_rows(self, n: int) -> None:
        self._row()
        self.rows[self.y : self.y] = [[] for _ in range(min(n, self.height))]
        del self.rows[self.top + self.height :]

    def _delete_rows(self, n: int) -> None:
        del self.rows[self.y : self.y + n]
        self._row()

    def _paint(self, params: str) -> None:
        parts = params.split(";")
        while parts:
            code, *details = parts.pop(0).split(":")
            code = _number(code)
            if code in (38, 48, 58):
                # 38;5;208 and 38;2;255;128;0, or the same with colons and one more place in it: 38:2::255:128:0
                if not details and parts:
                    details = [parts.pop(0)]
                    count = {"5": 1, "2": 3}.get(details[0], 0)
                    details += parts[:count]
                    del parts[:count]
                elif details[:1] == ["2"] and len(details) > 4:
                    del details[1]
                if code != 58:  # the colour of an underline
                    self._set(**{"colour" if code == 38 else "background": _extended([_number(d) for d in details])})
            elif code == 0:
                self.style = PLAIN
            elif code == 4 and details:  # curly, dotted, or none
                self._set(underline=details[0] != "0")
            elif code in FLAGS:
                self._set(**{FLAGS[code]: True})
            elif code in OFF:
                self._set(**dict.fromkeys(OFF[code], False))
            elif 30 <= code <= 37:
                self._set(colour=code - 30)
            elif 90 <= code <= 97:
                self._set(colour=code - 82)
            elif 40 <= code <= 47:
                self._set(background=code - 40)
            elif 100 <= code <= 107:
                self._set(background=code - 92)
            elif code == 39:
                self._set(colour=None)
            elif code == 49:
                self._set(background=None)

    def _set(self, **changes) -> None:
        self.style = replace(self.style, **changes)


def _number(text: str) -> int:
    """Nobody needs more than five digits, and nobody should wait for a million of them."""
    return int(text[:5]) if text.isdigit() else 0


def _extended(numbers: list[int]) -> Colour:
    """5, n is one of 256 colours, and 2, r, g, b is any colour."""
    match numbers:
        case [2, r, g, b]:
            return "#" + "".join(f"{min(c, 255):02x}" for c in (r, g, b))
        case [5, n] if n < 16:
            return n
        case [5, n] if n >= 232:
            return "#" + f"{8 + (min(n, 255) - 232) * 10:02x}" * 3
        case [5, n]:
            steps = (0, 95, 135, 175, 215, 255)
            n -= 16
            return "#" + "".join(f"{steps[i]:02x}" for i in (n // 36, n // 6 % 6, n % 6))
    return None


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
