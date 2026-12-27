#!/usr/bin/env bash
# Puts the page together in dist/. Python for the browser comes from npm, like the fonts.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf dist && mkdir -p dist/pyodide
cp site/{index.html,style.css,main.js,icon.svg,sample.txt,preview.png} docs/demo.svg dist/

packages=$(mktemp -d)
trap 'rm -rf "$packages"' EXIT
npm install --silent --no-audit --no-fund --prefix "$packages" pyodide@314.0.8 @fontsource/ibm-plex-sans@6 @fontsource/ibm-plex-mono@6
cp "$packages"/node_modules/pyodide/{pyodide.mjs,pyodide.asm.mjs,pyodide.asm.wasm,python_stdlib.zip,pyodide-lock.json} dist/pyodide/
fonts="$packages"/node_modules/@fontsource
cp "$fonts"/ibm-plex-sans/files/ibm-plex-sans-latin-400-normal.woff2 dist/plex.woff2
cp "$fonts"/ibm-plex-sans/files/ibm-plex-sans-latin-600-normal.woff2 dist/plex-bold.woff2
cp "$fonts"/ibm-plex-mono/files/ibm-plex-mono-latin-400-normal.woff2 dist/plex-mono.woff2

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
