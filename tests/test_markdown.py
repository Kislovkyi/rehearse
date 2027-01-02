import random

import pytest

from rehearse.markdown import MarkdownError, find, unfinished, update, write

README = """\
# tool

<!-- rehearse docs/demo.svg columns=60 -->
```console
$ tool --help
old help

$ tool "one
> two"
```

```console
$ rm -rf everything
```
"""


def test_only_marked_blocks_are_examples():
    (example,) = find(README)
    assert example.line == 3
    assert example.drawing == "docs/demo.svg"
    assert example.options == {"columns": 60}
    assert [c.text for c in example.commands] == ["tool --help", 'tool "one\ntwo"']


def test_nothing_changes_if_the_output_is_the_same():
    assert update(README, find(README)) == README


def test_new_output_goes_into_its_block():
    examples = find(README)
    examples[0].commands[0].output = ["new", "help"]
    assert update(README, examples) == README.replace("old help", "new\nhelp")


def test_commands_in_the_comment():
    (example,) = find("<!-- rehearse a.svg\n$ one\n$ two \\\n  three\n-->\n![](a.svg)\n")
    assert example.block is None
    assert [c.lines for c in example.commands] == [["one"], ["two \\", "  three"]]


def test_indented_block_in_a_list():
    source = "- step\n\n  <!-- rehearse -->\n  ```console\n  $ a\n    old\n  ```\n"
    (example,) = find(source)
    assert example.commands[0].output == ["  old"]
    example.commands[0].output = ["new", "", "x"]
    assert update(source, [example]) == "- step\n\n  <!-- rehearse -->\n  ```console\n  $ a\n  new\n\n  x\n  ```\n"


@pytest.mark.parametrize("character", "\v\f\x1c\x1d\x1e\x85\u2028\u2029")
def test_a_line_ends_only_where_markdown_ends_it(character):
    (example,) = find(f"<!-- rehearse -->\n```console\n$ a\nb{character}$ c\n```\n")
    assert [(c.text, c.output) for c in example.commands] == [("a", [f"b{character}$ c"])]


def test_an_example_that_is_quoted_is_not_run():
    assert find("````markdown\n<!-- rehearse -->\n```console\n$ a\n```\n````\n") == []


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("<!-- rehearse -->\ntext\n", "no console block"),
        ("<!-- rehearse -->\n```python\n$ a\n```\n", "no console block"),
        ("<!-- rehearse -->\n```console\nhello\n```\n", "output without a command"),
        ("<!-- rehearse -->\n```console\n```\n", "no command"),
        ("<!-- rehearse colour=red -->\n```console\n$ a\n```\n", "neither"),
        ("<!-- rehearse columns=wide -->\n```console\n$ a\n```\n", "columns"),
        ('<!-- rehearse ignore="(" -->\n```console\n$ a\n```\n', "ignore"),
        ("<!-- rehearse columns=0 -->\n```console\n$ a\n```\n", "columns has to be between"),
        ("<!-- rehearse\n$ a\n-->\n", "need a drawing"),
        ("<!-- rehearse -->\n```console\n$ for i in 1 2; do\n```\n", "not complete: for i in 1 2; do"),
    ],
)
def test_mistakes_are_explained(source, message):
    with pytest.raises(MarkdownError, match=message) as error:
        find("\n\n" + source)
    assert error.value.line == 3


def test_empty_lines_between_commands_stay():
    (example,) = find("<!-- rehearse -->\n```console\n$ a\n\n\n$ b\n```\n")
    assert write(example.commands) == "$ a\n\n\n$ b\n"


def test_loops_and_here_documents_have_several_lines():
    (example,) = find(
        "<!-- rehearse -->\n```console\n$ for i in 1 2; do\n>   echo $i\n> done\n1\n2\n$ cat <<EOF\n> $ a\n> EOF\n```\n"
    )
    assert [c.text for c in example.commands] == ["for i in 1 2; do\n  echo $i\ndone", "cat <<EOF\n$ a\nEOF"]
    assert example.commands[0].output == ["1", "2"]
    assert example.commands[1].output == []


@pytest.mark.parametrize(
    ("command", "open_"),
    [
        ("echo a", False),
        ("cat <<EOF", True),
        ("cat <<-'EOF'\n\ta", True),
        ("cat <<EOF\na\nEOF", False),
        ("cat <<A; cat <<B\na\nA", True),
        ("echo $((1 << 3)) 'a << b' <<< c", False),
        ("echo 'a", True),
        ("echo a |", True),
        ("if true; then", True),
        ("echo a \\", True),
        ("echo )", False),  # wrong, but another line would not help
        ("# note", False),
    ],
)
def test_knows_when_the_shell_would_ask_for_more(command, open_):
    assert unfinished(command) is open_


def test_output_never_becomes_a_command():
    source = "<!-- rehearse -->\n```console\n$ cat notes\n```\n"
    examples = find(source)
    examples[0].commands[0].output = ["how to clean up:", "$ rm -rf build"]
    with pytest.raises(MarkdownError, match="would be run as a command next time"):
        update(source, examples)


def test_a_code_block_in_the_output_gets_a_longer_fence_around_it():
    source = "<!-- rehearse -->\n```console\n$ cat doc.md\n```\ntext\n"
    examples = find(source)
    examples[0].commands[0].output = ["```sh", "make", "```", "bye"]
    new = update(source, examples)
    assert new == "<!-- rehearse -->\n````console\n$ cat doc.md\n```sh\nmake\n```\nbye\n````\ntext\n"
    assert update(new, find(new)) == new


@pytest.mark.parametrize("closing", ["```", " ```", "   ````", "```   "])
def test_the_text_after_a_block_is_safe(closing):
    rest = f"\n{closing}\nImportant.\n\n```python\nprint()\n```\n"
    source = "<!-- rehearse -->\n```console\n$ a\nold" + rest
    examples = find(source)
    examples[0].commands[0].output = ["new"]
    assert update(source, examples) == source.replace("old", "new")


PROSE = [
    "Text.",
    "",
    "# Title",
    "    indented",
    "- item",
    "`$ inline`",
    "$ not a command",
    "<!-- a comment -->",
    "~~~\n$ quoted\n~~~",
]
OUTPUT = [
    "",
    "ok",
    "  indented",
    "> quoted",
    "```",
    "```python",
    "~~~",
    "````",
    "$ evil",
    "$",
    "-->",
    "<!-- rehearse -->",
    "| a | b |",
    "\\",
]
COMMANDS = ["a", "a --b 'c d'", "a \\\n  b", "echo 'x\ny'", "for i in 1; do\n  a\ndone", "cat <<E\n$ a\n```\nE", "# note"]


def around(source):
    """Everything that is not inside of an example."""
    places = [0, *(place for e in find(source) for place in (e.block.start, e.block.end)), len(source)]
    return [source[a:b] for a, b in zip(places[::2], places[1::2], strict=True)]


@pytest.mark.parametrize("seed", range(300))
def test_only_output_ever_changes(seed):
    """Random files with random output: whatever happens, commands and text stay as they are."""
    pick = random.Random(seed)

    def text() -> str:
        return "\n".join(pick.choices(PROSE, k=pick.randint(0, 4)))

    parts = [text()]
    for _ in range(pick.randint(1, 3)):
        fence, indent = pick.choice(["```", "~~~", "`````"]), pick.choice(["", "", "  "])
        lines = []
        for command in pick.sample(COMMANDS, k=pick.randint(1, 3)):
            first, *more = command.split("\n")
            lines += [f"$ {first}", *(f"> {m}" for m in more), *pick.choices(["old", "", "older"], k=pick.randint(0, 2))]
        block = [f"{fence}console", *lines, pick.choice([fence, fence + fence[0]])]
        parts += ["<!-- rehearse -->", *(f"{indent}{line}".rstrip() for line in block), text()]
    source = "\n".join(parts) + "\n"

    examples = find(source)
    commands = [[c.text for c in e.commands] for e in examples]
    for example in examples:
        for command in example.commands:
            command.output = pick.choices(OUTPUT, k=pick.randint(0, 3))
            while command.output and not command.output[-1]:
                command.output.pop()
    try:
        new = update(source, examples)
    except MarkdownError:
        assert any(line.startswith("$") for e in examples for c in e.commands for line in c.output)
        return
    again = find(new)
    assert [[c.text for c in e.commands] for e in again] == commands
    assert [[c.output for c in e.commands] for e in again] == [[c.output for c in e.commands] for e in examples]
    assert around(new) == around(source)
    assert update(new, again) == new
