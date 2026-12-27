import pytest

from rehearse.markdown import MarkdownError, find, update, write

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
    assert example.span is None
    assert [c.lines for c in example.commands] == [["one"], ["two \\", "  three"]]


def test_indented_block_in_a_list():
    source = "- step\n\n  <!-- rehearse -->\n  ```console\n  $ a\n    old\n  ```\n"
    (example,) = find(source)
    assert example.commands[0].output == ["  old"]
    example.commands[0].output = ["new", "", "x"]
    assert update(source, [example]) == "- step\n\n  <!-- rehearse -->\n  ```console\n  $ a\n  new\n\n  x\n  ```\n"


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
        ("<!-- rehearse\n$ a\n-->\n", "need a drawing"),
    ],
)
def test_mistakes_are_explained(source, message):
    with pytest.raises(MarkdownError, match=message) as error:
        find("\n\n" + source)
    assert error.value.line == 3


def test_empty_lines_between_commands_stay():
    (example,) = find("<!-- rehearse -->\n```console\n$ a\n\n\n$ b\n```\n")
    assert write(example.commands) == "$ a\n\n\n$ b\n"
