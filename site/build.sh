#!/usr/bin/env bash
# Puts the page together in dist/. Python for the browser comes from npm, like the fonts.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf dist && mkdir -p dist/pyodide
cp site/{index.html,style.css,main.js,icon.svg,sample.txt,preview.png} docs/demo.svg dist/

packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
npm install --silent --no-audit --no-fund --prefix "$packages" pyodide@314.0.8 @fontsource/bowlby-one@6 @fontsource-variable/jetbrains-mono@5
cp "$packages"/node_modules/pyodide/{pyodide.mjs,pyodide.asm.mjs,pyodide.asm.wasm,python_stdlib.zip,pyodide-lock.json} dist/pyodide/
cp "$packages"/node_modules/@fontsource/bowlby-one/files/bowlby-one-latin-400-normal.woff2 dist/bowlby.woff2
cp "$packages"/node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2 dist/mono.woff2

PYTHONPATH=src python3 - <<'PY'
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

with ZipFile("dist/rehearse.zip", "w", ZIP_DEFLATED) as package:
    for module in sorted(Path("src/rehearse").glob("*.py")):
        package.write(module, f"rehearse/{module.name}")

# the first drawing on the page, made by the code that the page also runs
code = re.search(r"const DRAW = `\n(.*?)`;", Path("site/main.js").read_text(), re.S)[1].replace("\\\\", "\\")
exec(code)
Path("dist/sample.svg").write_text(picture(Path("site/sample.txt").read_text()))  # noqa: F821
PY
