/** The tool on the page: the Python package itself, running in the browser. */

const session = document.getElementById("session");
const drawing = document.getElementById("drawing");
const save = document.getElementById("save");
const state = document.getElementById("state");

session.value = await (await fetch("sample.txt")).text();

const DRAW = `
from rehearse.drawing import Scene, draw
from rehearse.markdown import MarkdownError, parse, write
from rehearse.screen import Screen, cells

def picture(text):
    commands = parse(text.replace("\\t", "    ").rstrip())
    if not commands:
        raise MarkdownError(0, "Commands start with $ and a space.")
    screens = []
    for command in commands:
        screen = Screen(400)
        screen.feed("\\r\\n".join(command.output))
        screens.append(screen)
    widths = [len(row) for s in screens for row in s.lines] + [2 + len(line) for c in commands for line in c.lines]
    columns = min(max(40, *widths), 120)
    return draw([Scene(c.lines, s.lines) for c, s in zip(commands, screens)], columns=columns, transcript=write(commands).rstrip())
`;

let python;
/** About 5 MB, so it is only loaded when somebody starts to use it. */
function start() {
  python ??= (async () => {
    state.textContent = "Loading Python";
    const { loadPyodide } = await import("./pyodide/pyodide.mjs");
    const pyodide = await loadPyodide();
    pyodide.unpackArchive(await (await fetch("rehearse.zip")).arrayBuffer(), "zip");
    pyodide.runPython(DRAW);
    state.textContent = "";
    return pyodide.globals.get("picture");
  })().catch((error) => {
    state.textContent = "Python did not load. Check your connection and type again.";
    python = undefined;
    throw error;
  });
  return python;
}

let url;
async function draw() {
  const picture = await start();
  try {
    const svg = picture(session.value);
    URL.revokeObjectURL(url);
    url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
    drawing.src = save.href = url;
    state.textContent = `${(svg.length / 1024).toFixed(1)} KB`;
  } catch (error) {
    // the last line of a Python traceback is the message
    state.textContent = error.message.trim().split("\n").at(-1).replace(/^[\w.]+: /, "");
  }
}

session.addEventListener("focus", () => void start(), { once: true });
let timer;
session.addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(draw, 350);
});
