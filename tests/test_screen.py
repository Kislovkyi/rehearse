"""The screen is compared with pyte, a terminal emulator that somebody else wrote."""

import random
import unicodedata

import pyte
import pytest

from rehearse.screen import Screen, Style


def lines(data: str, columns: int = 20) -> list[str]:
    screen = Screen(columns)
    screen.feed(data)
    return screen.text


TEXT = ["a", "bc", "word ", "longer words, more of them", "ü", "0123456789", "e\u0301"]
MOVES = [
    *("\r", "\n", "\r\n", "\b", "\t", "\x1b[A", "\x1b[2A", "\x1b[B", "\x1b[999B", "\x1b[3C", "\x1b[2D", "\x1b[2E", "\x1b[2F"),
    *("\x1b[G", "\x1b[5G", "\x1b[H", "\x1b[2;4H", "\x1b[3d", "\x1b7\x1b[3;3Hsaved\x1b8", "\x1bM", "\x1bD"),
]
CHANGES = [
    *("\x1b[K", "\x1b[1K", "\x1b[2K", "\x1b[49m\x1b[J", "\x1b[49m\x1b[1J", "\x1b[49m\x1b[2J"),
    *("\x1b[2X", "\x1b[49m\x1b[3@", "\x1b[2P", "\x1b[L", "\x1b[2L", "\x1b[M", "\x1b[2M"),
]
SILENT = ["\x1b[?25l", "\x1b]0;title\x07", "\x1b]8;;https://example.com\x1b\\", "\x1b(B", "\x1b[>c", "\x1b=", "\x07"]
COLOURS = [
    *("\x1b[31m", "\x1b[1;92m", "\x1b[44m", "\x1b[103m", "\x1b[0m", "\x1b[m", "\x1b[39m", "\x1b[49m", "\x1b[38;5;208m"),
    *("\x1b[48;5;240;1m", "\x1b[38;2;1;2;3;4m", "\x1b[3m", "\x1b[4m", "\x1b[9m", "\x1b[22m", "\x1b[23m", "\x1b[24m", "\x1b[29m"),
]
NAMES = ["black", "red", "green", "brown", "blue", "magenta", "cyan", "white"]


# Left out where pyte differs from xterm: ESC E does not return to the first column, erasing the
# screen and inserting characters ignores the background, and half a wide character stays.
@pytest.mark.parametrize("height", [4, 30])
@pytest.mark.parametrize("seed", range(400))
def test_agrees_with_another_terminal(seed, height):
    choose = random.Random(seed)
    ours, theirs = Screen(20, height), pyte.Screen(20, height)
    stream = pyte.Stream(theirs)
    done = ""
    for piece in choose.choices(TEXT * 2 + MOVES + CHANGES + SILENT + COLOURS, k=choose.randint(1, 40)):
        # terminals disagree about what comes right after the last column has been filled
        ours.feed(piece)
        while ours._full:
            ours.feed(".")
            piece += "."
        stream.feed(piece)
        done += piece
        assert window(ours) == reference(theirs), repr(done)


def window(screen: Screen) -> list[list[tuple]]:
    return [
        [look(cell) for cell in row] + [look((" ", Style()))] * (20 - len(row))
        for row in [*screen.rows[screen.top :], *[[]] * screen.height][: screen.height]
    ]


def look(cell: tuple[str, Style]) -> tuple:
    character, style = cell
    if character == " ":  # of empty space only the background can be seen
        return character, style.background
    if character == "":
        return ("",)
    attributes = (style.bold, style.italic, style.underline, style.strike)
    return unicodedata.normalize("NFC", character), style.background, style.colour, attributes


def reference(screen: pyte.Screen) -> list[list[tuple]]:
    def colour(name: str) -> int | str | None:
        if name == "default":
            return None
        bright = name.removeprefix("bright")
        return NAMES.index(bright) + (8 if bright != name else 0) if bright in NAMES else f"#{name}"

    def cell(c) -> tuple[str, Style]:
        return c.data, Style(
            colour(c.fg), colour(c.bg), bold=c.bold, italic=c.italics, underline=c.underscore, strike=c.strikethrough
        )

    return [[look(cell(screen.buffer[y][x])) for x in range(screen.columns)] for y in range(screen.lines)]


@pytest.mark.parametrize("seed", range(200))
def test_survives_anything(seed):
    choose = random.Random(seed)
    screen = Screen(10, 5)
    screen.feed("".join(choose.choices("\x1b\x1b[[]?;:0123456789ABCDHJKLMPXmhlsu@8 7a日\r\n\t\x07\x9b\uffff", k=400)))
    assert all(len(row) <= 10 for row in screen.rows)
    assert screen.top <= screen.y < screen.top + 5
    assert 0 <= screen.x < 10


def test_what_scrolls_out_is_kept_and_cannot_change():
    screen = Screen(20, 3)
    screen.feed("one\r\ntwo\r\nthree\r\nfour\r\nfive\x1b[H\x1b[KTHREE")
    assert screen.text == ["one", "two", "THREE", "four", "five"]
    screen.feed("\x1b[H\x1b[2J\x1b[3Jclear")
    assert screen.text == ["clear"]


def test_a_huge_number_costs_nothing():
    screen = Screen(20, 50)
    screen.feed("a\x1b[5000000B\x1b[" + "9" * 5000 + "Lb\x1b[99999999b")
    assert len(screen.rows) < 200


def test_a_program_with_a_screen_of_its_own_leaves_nothing_behind():
    assert lines("before\r\n\x1b[?1049h\x1b[Hpage\r\npage\x1b[?1049lafter") == ["before", "after"]


def test_characters_can_be_repeated():
    assert lines("-\x1b[4b|") == ["-----|"]


def test_a_progress_bar_leaves_only_its_last_state():
    assert lines("\r 10%\r 50%\r100%\r\ndone\r\n") == ["100%", "done"]


def test_wide_characters_and_accents():
    assert lines("日本語", columns=5) == ["日本", "語"]
    assert lines("日本\rx") == ["x 本"]  # half a character cannot stay
    assert lines("日本\x1b[2Gx") == [" x本"]
    assert lines("e\u0301a") == ["e\u0301a"]
    assert lines("日本\x1b[1G\x1b[@") == [" 日本"]
    assert lines("日本\x1b[2G\x1b[P") == [" 本"]


def test_colours():
    screen = Screen()
    screen.feed("\x1b[1;32mok\x1b[0m \x1b[38;5;208mA\x1b[38;2;1;2;3mB\x1b[48;5;232mC\x1b[95;7mD\x1b[39;49;27mE")
    styles = [style for _, style in screen.lines[0]]
    assert styles[0] == styles[1] == Style(colour=2, bold=True)
    assert styles[2] == Style()
    assert [s.colour for s in styles[3:]] == ["#ff8700", "#010203", "#010203", 13, None]
    assert [s.background for s in styles[3:]] == [None, None, "#080808", "#080808", None]
    assert [s.reverse for s in styles[3:]] == [False, False, False, True, False]


def test_colours_with_colons():
    screen = Screen()
    screen.feed(
        "\x1b[38:2::255:128:4mA\x1b[38:2:1:2:3mB\x1b[48:5:232mC\x1b[0;4:3mD\x1b[4:0mE\x1b[4;58;5;1mF\x1b[58:2::1:3:4;24mG"
    )
    styles = [style for _, style in screen.lines[0]]
    assert [s.colour for s in styles] == ["#ff8004", "#010203", "#010203", None, None, None, None]
    assert styles[2].background == "#080808"
    assert [s.underline for s in styles] == [False, False, False, True, False, True, False]
    assert not any(s.bold or s.italic for s in styles)


def test_a_line_can_be_painted_to_its_end():
    screen = Screen(20)
    screen.feed("\x1b[41mred\x1b[K\x1b[0m\r\nplain\x1b[K")
    assert [len(row) for row in screen.lines] == [20, 5]
    assert screen.lines[0][-1] == (" ", Style(background=1))


def test_an_erased_screen_keeps_the_background():
    screen = Screen(5, 3)
    screen.feed("a\r\nb\x1b[41m\x1b[J")
    assert [len(row) for row in screen.lines] == [1, 5, 5]


def test_next_line():
    assert lines("ab\x1bEc") == ["ab", "c"]


def test_background_at_the_end_of_a_line_is_not_empty_space():
    screen = Screen()
    screen.feed("a\x1b[41m   \x1b[0m   ")
    assert len(screen.lines[0]) == 4
    assert screen.text == ["a"]
