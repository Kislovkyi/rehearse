import re
import unicodedata

import pytest

from rehearse.cli import main, recorded


@pytest.fixture
def readme(tmp_path):
    def create(text: str):
        path = tmp_path / "README.md"
        path.write_text(text)
        return path

    return create


def block(commands: str, options: str = "") -> str:
    return f"<!-- rehearse {options}-->\n```console\n{commands}\n```\n"


def test_update_then_check(readme, capsys):
    path = readme(block("$ echo now\nbefore", "docs/a.svg "))
    assert main(["--check", str(path)]) == 1
    assert "-before" in capsys.readouterr().out
    assert "before" in path.read_text()  # a check changes nothing
    assert not (path.parent / "docs/a.svg").exists()

    assert main([str(path)]) == 0
    assert path.read_text() == block("$ echo now\nnow", "docs/a.svg ")
    assert recorded((path.parent / "docs/a.svg").read_text()) == "$ echo now\nnow"
    assert main(["--check", str(path)]) == 0


def test_a_drawing_can_be_out_of_date(readme):
    path = readme("<!-- rehearse a.svg\n$ cat number\n-->\n")
    (path.parent / "number").write_text("1")
    assert main([str(path)]) == 0
    assert main(["--check", str(path)]) == 0
    (path.parent / "number").write_text("2 < 3")
    assert main(["--check", str(path)]) == 1
    assert main([str(path)]) == 0
    assert recorded((path.parent / "a.svg").read_text()) == "$ cat number\n2 < 3"


def test_a_drawing_with_old_colours_is_out_of_date(readme, capsys):
    path = readme(block("$ cat log\npassed", "a.svg "))
    log, drawing = path.parent / "log", path.parent / "a.svg"
    log.write_text("\x1b[32mpassed\x1b[0m\n")
    assert main([str(path)]) == 0
    assert main(["--check", str(path)]) == 0
    before = drawing.read_text()

    log.write_text("\x1b[31mpassed\x1b[0m\n")
    capsys.readouterr()
    assert main(["--check", str(path)]) == 1
    assert "a.svg shows other colours or options" in capsys.readouterr().out
    assert drawing.read_text() == before
    assert main([str(path)]) == 0
    assert "drawn again" in capsys.readouterr().out
    assert main(["--check", str(path)]) == 0

    # drawings that were made before there was a fingerprint are fine until something else changes
    drawing.write_text(re.sub(' data-shows="[^"]*"', "", before))
    assert main(["--check", str(path)]) == 0


@pytest.mark.parametrize("option", ["columns=30", "rows=1", "prompt=%", "plays=1"])
def test_a_drawing_with_old_options_is_out_of_date(readme, option):
    path = readme("<!-- rehearse a.svg\n$ echo hi\n-->\n")
    assert main([str(path)]) == 0
    path.write_text(f"<!-- rehearse a.svg {option}\n$ echo hi\n-->\n")
    assert main(["--check", str(path)]) == 1
    assert main([str(path)]) == 0
    assert main(["--check", str(path)]) == 0


def test_colours_of_what_is_ignored_do_not_count(readme):
    path = readme(block("$ cat log\nin 7 ms, passed", r'a.svg ignore="\d+ ms" '))
    log = path.parent / "log"
    log.write_text("in \x1b[32m7 ms\x1b[0m, passed\n")
    assert main([str(path)]) == 0
    log.write_text("in \x1b[31m9000 ms\x1b[0m, passed\n")
    assert main(["--check", str(path)]) == 0
    log.write_text("in \x1b[31m9000 ms\x1b[0m, \x1b[1mpassed\x1b[0m\n")
    assert main(["--check", str(path)]) == 1


def test_what_always_changes_can_be_ignored(readme):
    path = readme(block("$ echo done in $RANDOM ms\ndone in 7 ms", r'a.svg ignore="\d+ ms" '))
    assert main([str(path)]) == 0
    drawing = (path.parent / "a.svg").read_text()
    text = path.read_text()
    assert "in 7 ms" in text  # good enough, so it stays
    assert main(["--check", str(path)]) == 0
    assert main([str(path)]) == 0
    assert path.read_text() == text
    assert (path.parent / "a.svg").read_text() == drawing


def test_colours_are_only_in_the_drawing(readme):
    path = readme(block(r"$ printf '\033[31mred\033[0m\n'", "a.svg "))
    main([str(path)])
    assert path.read_text() == block("$ printf '\\033[31mred\\033[0m\\n'\nred", "a.svg ")
    assert 'class="p1"' in (path.parent / "a.svg").read_text()


def test_windows_line_ends_stay(readme):
    path = readme("")
    path.write_bytes(("Text\n\n" + block("$ echo hi\nold")).replace("\n", "\r\n").encode())
    assert main([str(path)]) == 0
    assert path.read_bytes() == ("Text\n\n" + block("$ echo hi\nhi")).replace("\n", "\r\n").encode()


@pytest.mark.parametrize("start", ["# x\n\r\n", "\ufeff"])
def test_an_example_is_found_in_an_unusual_file(readme, start):
    example = block("$ echo hi\nold").replace("\n", "\r\n")
    path = readme("")
    path.write_bytes((start + example).encode())
    assert main(["--check", str(path)]) == 1
    assert main([str(path)]) == 0
    assert path.read_bytes() == (start + example.replace("old", "hi")).encode()
    assert main(["--check", str(path)]) == 0


def test_an_update_is_enough_for_any_character(readme):
    path = readme(block("$ cat notes", "a.svg "))
    # controls, formats and all kinds of space
    unusual = [c for c in map(chr, range(0x10000)) if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Zs")]
    (path.parent / "notes").write_text("\n".join(f"a{c}b" for c in unusual), newline="")
    assert main([str(path)]) == 0
    assert main(["--check", str(path)]) == 0


def test_output_that_looks_like_a_command_is_refused(readme, capsys):
    path = readme(block("$ cat notes"))
    (path.parent / "notes").write_text("$ touch PWNED\n")
    before = path.read_bytes()
    assert main([str(path)]) == 2
    assert "would be run as a command next time" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_a_refused_output_changes_no_drawing(readme):
    path = readme(block("$ cat notes", "docs/a.svg "))
    (path.parent / "notes").write_text("$ touch PWNED\n")
    assert main([str(path)]) == 2
    assert not (path.parent / "docs").exists()


def test_an_example_that_fails_leaves_the_others_alone(readme, capsys):
    before = block("$ cat number\n1", "a.svg ")
    path = readme(before)
    number, drawing = path.parent / "number", path.parent / "a.svg"
    number.write_text("1")
    assert main([str(path)]) == 0
    old = drawing.read_text()

    number.write_text("2")
    path.write_text(before + "\n" + block("$ sleep 60", "timeout=0.3 "))
    capsys.readouterr()
    assert main([str(path)]) == 2
    assert capsys.readouterr().err.endswith("\nNothing was changed.\n")
    assert path.read_text().startswith(before)
    assert drawing.read_text() == old


def test_mistakes_have_a_line_number(readme, capsys):
    path = readme("# x\n\n<!-- rehearse -->\n")
    assert main([str(path)]) == 2
    assert f"{path}:3: there is no console block" in capsys.readouterr().err


def test_a_file_without_examples(readme, capsys):
    assert main([str(readme("# x\n"))]) == 0
    assert "no examples" in capsys.readouterr().out
