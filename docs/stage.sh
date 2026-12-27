# A tiny project whose README has not kept up with it. The demo in the README of rehearse plays in here.
cd "$(mktemp -d)" || exit
git init -q
cat > hello <<'SCRIPT'
#!/bin/sh
echo "Hello, $1!"
SCRIPT
chmod +x hello
cat > README.md <<'MARKDOWN'
# hello

<!-- rehearse -->
```console
$ ./hello world
Hi world
```
MARKDOWN
