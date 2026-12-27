import pytest

from rehearse.session import SessionError, run


def outputs(*commands, **options):
    return [r.output.replace("\r\n", "\n") for r in run(list(commands), **options)]


def test_every_command_gets_its_own_output():
    assert outputs("echo one", "true", "echo two; echo three >&2") == ["one\n", "", "two\nthree\n"]


def test_commands_share_a_shell(tmp_path):
    assert outputs("cd /", "x=5", "echo $PWD $x", directory=tmp_path) == ["", "", "/ 5\n"]


def test_programs_see_a_terminal_of_the_right_width():
    assert outputs("test -t 1 && tput cols", columns=61) == ["61\n"]


def test_setup_is_not_shown():
    assert outputs("echo $x", setup="echo secret; x=1") == ["1\n"]


def test_exit_codes():
    assert [r.code for r in run(["false", "exit_does_not_exist", "true"])] == [1, 127, 0]


def test_waiting_for_input_ends():
    assert outputs("cat", "echo next") == ["", "next\n"]


def test_a_command_that_never_ends():
    with pytest.raises(SessionError, match=r"still running after 0\.3 seconds"):
        run(["sleep 60"], timeout=0.3)


def test_a_command_that_closes_the_shell():
    with pytest.raises(SessionError, match="the shell ended during: exit 3"):
        run(["echo a", "exit 3", "echo b"])


def test_quotes_and_several_lines():
    assert outputs("echo 'it'\"'\"'s' \\\n  fine", "for i in 1 2\ndo echo $i\ndone") == ["it's fine\n", "1\n2\n"]


def test_a_program_in_the_background_does_not_block():
    assert outputs("sleep 30 &>/dev/null & echo started") == ["started\n"]
