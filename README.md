# rehearse

Runs the terminal examples in your README again, so they always show what really happens. And it draws them.

<!-- rehearse docs/demo.svg columns=66 setup=". docs/stage.sh"
$ cat hello
$ rehearse --check
$ rehearse
$ rehearse --check
-->
<a href="https://kislovkyi.github.io/rehearse/"><img src="docs/demo.svg" alt="rehearse finds an example in a README that is out of date, updates it and is content with it afterwards" width="100%"></a>

The example in a README is written once, and then the program changes. rehearse treats it like a test: it runs the commands in a real terminal and compares. The drawing above is made by rehearse from [the source of this file](README.md?plain=1), and the build of this repository fails when it is no longer true.

**[Draw your own](https://kislovkyi.github.io/rehearse/)** in the browser, without installing anything.

## Use it

```bash
uvx --from git+https://github.com/Kislovkyi/rehearse rehearse
```

It needs Python 3.11 and bash, and has no dependencies.

Put a comment above a console block. Nobody sees it on the page.

````markdown
<!-- rehearse -->
```console
$ ./hello world
Hello, world!
```
````

`rehearse` runs the lines that start with `$` and writes the current output below them. `rehearse --check` changes nothing and fails if something is different. Blocks without the comment are never run.

**With a drawing.** Name a file, and the session is also saved as an animated SVG that types the commands. If you only want the drawing, put the commands into the comment:

```markdown
<!-- rehearse docs/demo.svg
$ ./hello world
-->
![](docs/demo.svg)
```

It is a few kilobytes, sharp at every size, follows the light or dark theme and stands still for people who prefer that. The text is in there as text, so screen readers can read it. The check also notices when only the colours are different.

**In GitHub Actions**, after your program has been built:

```yaml
- uses: Kislovkyi/rehearse@main
```

## Options

They go into the comment, like `<!-- rehearse docs/demo.svg columns=60 -->`.

| | |
| --- | --- |
| `columns=80` | width of the terminal |
| `rows=20` | the drawing scrolls instead of growing |
| `setup=". docs/stage.sh"` | runs first and is not shown, for example to go into an example project |
| `ignore="\d+ ms"` | a regular expression for what is different every time |
| `timeout=60` | seconds until a command counts as stuck |
| `prompt="%"` | only in the drawing |
| `plays=1` | the drawing plays once and stops at the end, instead of starting again |

## How it works

- **One shell, one terminal.** All commands of a block run in the same bash, on a pseudo terminal, so programs show their colours, and `cd`, `$?` and aliases work. Language and colours do not depend on the machine. An invisible mark before and after each command tells their output apart. See [session.py](src/rehearse/session.py).
- **What you see, not what was printed.** Progress bars rewrite their line. The output goes through a small terminal emulator, and only what is left on the screen counts. The tests compare every cell, colours included, with [pyte](https://github.com/selectel/pyte) on hundreds of random sequences. See [screen.py](src/rehearse/screen.py).
- **No frames and no script in the drawing.** Every line is in the file once. A cover slides off the command while it is typed, and CSS decides when a line appears. See [drawing.py](src/rehearse/drawing.py).

It is made for programs that print something and end. Programs that wait for keys, like editors, get none, and a command that prints more than 2 MB is stopped.

## License

[MIT](LICENSE)
