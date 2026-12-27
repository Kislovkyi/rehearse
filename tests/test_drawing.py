import re
from xml.etree import ElementTree

import pytest

from rehearse.drawing import Scene, draw
from rehearse.screen import Screen

SVG = "{http://www.w3.org/2000/svg}"


def scene(command: str, output: str = "", columns: int = 40) -> Scene:
    screen = Screen(columns)
    screen.feed(output)
    return Scene(command.split("\n"), screen.lines)


def texts(svg: str) -> list[str]:
    return [t.text for t in ElementTree.fromstring(svg).iter(f"{SVG}text")]


def test_everything_is_in_the_file_as_text():
    svg = draw([scene("make", "\x1b[32mbuilt\x1b[0m in 2 s & <1 MB>")], columns=40)
    assert texts(svg) == ["$", "make", "built", "in 2 s & <1 MB>", "$"]


def test_the_same_session_gives_the_same_file():
    scenes = [scene("a", "b\nc"), scene("d")]
    assert draw(scenes, columns=40) == draw(scenes, columns=40)


def test_every_class_that_is_used_has_a_rule():
    svg = draw([scene("ls", "\x1b[1;34mdir\x1b[0m \x1b[7mx\x1b[0m \x1b[3;4;9;2my\x1b[0m \x1b[42mz")], columns=40)
    style = svg[svg.index("<style>") : svg.index("</style>")]
    for classes in re.findall(r'class="([^"]*)"', svg):
        for name in classes.split():
            assert f".{name}{{" in style, name


def test_fixed_colours_win_over_the_theme():
    svg = draw([scene("x", "\x1b[48;5;223;38;5;16m 1\x1b[0m")], columns=40)
    (text,) = [t for t in ElementTree.fromstring(svg).iter(f"{SVG}text") if t.text == "1"]
    assert text.get("style") == "fill:#000000"  # not an attribute, the style sheet has a rule for all text
    assert 'style="fill:#ffd7af" d="M' in svg


def test_columns_line_up_in_any_font():
    svg = draw([scene("x", "ab日本c")], columns=40)
    (text,) = [t for t in ElementTree.fromstring(svg).iter(f"{SVG}text") if t.text == "ab日本c"]
    assert float(text.get("textLength")) == pytest.approx(7 * 8.4)


def test_long_commands_wrap_like_in_a_terminal():
    svg = draw([scene("0123456789" * 3)], columns=20)
    assert texts(svg) == ["$", "012345678901234567", "890123456789", "$"]


def test_height_is_limited_by_rows():
    tall = draw([scene("seq", "\n".join("123456789"))], columns=20)
    short = draw([scene("seq", "\n".join("123456789"))], columns=20, rows=4)
    height = lambda svg: int(ElementTree.fromstring(svg).get("height"))  # noqa: E731
    assert height(tall) - height(short) == (11 - 4) * 21
    assert "@keyframes up" in short
    assert "@keyframes up" not in tall


def test_wide_characters_in_commands_take_two_cells():
    svg = draw([scene("echo 日本語")], columns=40)
    (text,) = [t for t in ElementTree.fromstring(svg).iter(f"{SVG}text") if t.text == "echo 日本語"]
    assert float(text.get("textLength")) == pytest.approx(11 * 8.4)
    assert texts(draw([scene("日本語日本語")], columns=9)) == ["$", "日本語", "日本語", "$"]


def test_characters_that_xml_does_not_know():
    svg = draw([scene("a\uffffb", "\ufffe")], columns=40, transcript="$ a\uffffb\n\ufffe\x00")
    assert texts(svg) == ["$", "a\ufffdb", "\ufffd", "$"]


def test_a_drawing_can_play_once():
    svg = draw([scene("seq", "1\n2\n3")], columns=20, rows=2, plays=1)
    assert "step-end 1 forwards" in svg
    assert re.findall(r"animation:(\w+) [^}]*infinite", svg) == ["b"]  # only the cursor blinks on
