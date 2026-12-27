"""The screen is compared with pyte, a terminal emulator that somebody else wrote."""

import random

import pyte
import pytest

from rehearse.screen import Screen, Style


def lines(data: str, columns: int = 20) -> list[str]:
    screen = Screen(columns)
    screen.feed(data)
    return screen.text


def reference(data: str, columns: int, rows: int) -> list[str]:
    screen = pyte.Screen(columns, rows)
    pyte.Stream(screen).feed(data)
    text = [line.rstrip() for line in screen.display]
    while text and not text[-1]:
        text.pop()
    return text


PIECES = [
    *("a", "bc", "word ", "longer words, more of them", "ü", "0123456789"),
    *("\r", "\n", "\r\n", "\b", "\t"),
    *("\x1b[K", "\x1b[1K", "\x1b[2K", "\x1b[J", "\x1b[A", "\x1b[2A", "\x1b[B", "\x1b[3C", "\x1b[2D"),
    *("\x1b[G", "\x1b[5G", "\x1b[H", "\x1b[2;4H", "\x1b[3d", "\x1b[31m", "\x1b[0m", "\x1b[?25l", "\x1b]0;title\x07", "\x1b(B"),
]


@pytest.mark.parametrize("seed", range(400))
def test_agrees_with_another_terminal(seed):
    choose = random.Random(seed)
    data, screen = "", Screen(20)
    for piece in choose.choices(PIECES, k=choose.randint(1, 30)):
        # terminals disagree about moving and erasing right after the last column has been filled
        piece += "." if piece[-1] >= " " and piece[0] != "\x1b" else ""
        screen.feed(piece)
        while screen._full:
            screen.feed(".")
            piece += "."
        data += piece
    assert lines(data, 20) == reference(data, 20, 200), repr(data)


def test_a_progress_bar_leaves_only_its_last_state():
    assert lines("\r 10%\r 50%\r100%\r\ndone\r\n") == ["100%", "done"]


def test_wide_characters_and_accents():
    assert lines("日本語", columns=5) == ["日本", "語"]
    assert lines("日本\rx") == ["x 本"]  # half a character cannot stay
    assert lines("日本\x1b[2Gx") == [" x本"]
    assert lines("e\u0301a") == ["e\u0301a"]


def test_colours():
    screen = Screen()
    screen.feed("\x1b[1;32mok\x1b[0m \x1b[38;5;208mA\x1b[38;2;1;2;3mB\x1b[48;5;232mC\x1b[95;7mD\x1b[39;49;27mE")
    styles = [style for _, style in screen.lines[0]]
    assert styles[0] == styles[1] == Style(colour=2, bold=True)
    assert styles[2] == Style()
    assert [s.colour for s in styles[3:]] == ["#ff8700", "#010203", "#010203", 13, None]
    assert [s.background for s in styles[3:]] == [None, None, "#080808", "#080808", None]
    assert [s.reverse for s in styles[3:]] == [False, False, False, True, False]


def test_background_at_the_end_of_a_line_is_not_empty_space():
    screen = Screen()
    screen.feed("a\x1b[41m   \x1b[0m   ")
    assert len(screen.lines[0]) == 4
    assert screen.text == ["a"]
