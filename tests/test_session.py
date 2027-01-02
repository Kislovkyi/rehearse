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


def test_a_command_sees_how_the_one_before_it_ended():
    assert outputs("echo $?", "(exit 3)", "echo $?", "echo $?", setup="false") == ["0\n", "", "3\n", "0\n"]
    assert outputs("(exit 3)", "true", "echo $?")[-1] == "0\n"


def test_aliases():
    assert outputs("alias hi='echo hello'", "hi you", "greet", setup="alias greet='echo welcome'")[1:] == [
        "hello you\n",
        "welcome\n",
    ]


def test_tracing_shows_only_the_example():
    assert outputs("set -x", "echo hi; (exit 3)", "echo $?", "set +x", "echo hi") == [
        "",
        "+ echo hi\nhi\n+ exit 3\n",
        "+ echo 3\n3\n",
        "+ set +x\n",
        "hi\n",
    ]
    assert outputs("set -v", "echo hi") == ["", "echo hi\nhi\n"]


def test_a_mistake_does_not_end_the_session():
    mistake, after = outputs("echo )", "echo $?")
    assert mistake.startswith("bash: ") and "syntax error" in mistake
    assert after.strip() not in ("", "0")


def test_an_error_is_caught_where_it_happens():
    assert outputs("trap 'echo caught' ERR", "false", "true")[2] == ""


def test_waiting_for_input_ends():
    assert outputs("cat", "echo next") == ["", "next\n"]


def test_a_command_that_never_ends():
    with pytest.raises(SessionError, match=r"`sleep 60` is still running after 0\.3 seconds"):
        run(["true", "sleep 60", "true"], timeout=0.3)
    with pytest.raises(SessionError, match="the setup is still running"):
        run(["true"], setup="sleep 60", timeout=0.3)


def test_a_command_that_never_stops_printing():
    with pytest.raises(SessionError, match="`yes` printed more than 2 MB"):
        run(["true", "yes"], timeout=5)


def test_every_command_may_print_something():
    a_megabyte = "head -c 1000000 /dev/zero | tr '\\0' x"
    assert [len(o) for o in outputs(a_megabyte, a_megabyte, a_megabyte)] == [1_000_000] * 3


def test_every_command_has_its_own_time():
    assert outputs("sleep 0.4", "sleep 0.4", "echo done", timeout=0.7)[-1] == "done\n"


def test_messages_of_the_shell_look_like_at_home():
    missing, folder, inner = outputs("does_not_exist", "cd /does_not_exist", "bash -c does_not_exist")
    assert missing == "bash: does_not_exist: command not found\n"
    assert folder == "bash: cd: /does_not_exist: No such file or directory\n"
    # that line is one of the example and stays, only bash 3.2 has never printed it
    assert inner in ("bash: line 1: does_not_exist: command not found\n", "bash: does_not_exist: command not found\n")


def test_the_language_does_not_depend_on_the_machine(monkeypatch):
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert outputs("echo $LC_ALL $GITHUB_ACTIONS")[0].endswith(".UTF-8\n")


def test_colours_do_not_depend_on_the_machine(monkeypatch):
    names = ["NO_COLOR", "FORCE_COLOR", "COLORTERM", "LS_COLORS", "TERM_PROGRAM"]
    for name in names:
        monkeypatch.setenv(name, "1")
    assert outputs("echo " + "".join(f"[${name}]" for name in names)) == ["[][][][][]\n"]
    assert outputs("echo $LS_COLORS", setup="export LS_COLORS=di=35") == ["di=35\n"]


def test_a_command_that_closes_the_shell():
    with pytest.raises(SessionError, match="the shell ended during: exit 3"):
        run(["echo a", "exit 3", "echo b"])


def test_quotes_and_several_lines():
    assert outputs("echo 'it'\"'\"'s' \\\n  fine", "for i in 1 2\ndo echo $i\ndone") == ["it's fine\n", "1\n2\n"]


def test_a_program_in_the_background_does_not_block():
    assert outputs("sleep 30 &>/dev/null & echo started") == ["started\n"]
