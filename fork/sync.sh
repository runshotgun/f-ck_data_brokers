#!/bin/sh
# Brings this fork level with upstream: merges upstream main into the fork's main, runs the tests, and pushes only
# when the merge is clean and the tests pass. A conflict stops and names the files, so a person resolves it; nothing
# is guessed. A merge, not a rebase: every commit an installed copy or a Docker image pins stays on main.
# Usage: fork/sync.sh [--no-push]
set -eu
UPSTREAM_URL=https://github.com/gary23w/f-ck_data_brokers.git
cd "$(git rev-parse --show-toplevel)"

git remote get-url upstream >/dev/null 2>&1 || git remote add upstream "$UPSTREAM_URL"
if [ "$(git remote get-url upstream)" != "$UPSTREAM_URL" ]; then echo "The upstream remote does not point at $UPSTREAM_URL." >&2; exit 1; fi
if [ "$(git rev-parse --abbrev-ref HEAD)" != main ]; then echo "Check out main first." >&2; exit 1; fi
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then echo "Commit or set aside your local changes first." >&2; exit 1; fi

git fetch --quiet origin main
git fetch --quiet upstream main
git merge --ff-only --quiet origin/main  # level with the fork on GitHub first
before=$(git rev-parse HEAD)
if git merge-base --is-ancestor upstream/main HEAD; then
  echo "Already level with upstream $(git rev-parse --short upstream/main)."
  exit 0
fi

echo "Upstream code changes since the last sync (the broker lists are left out; read these before you deploy):"
git diff --stat "$before"...upstream/main -- . ':(exclude)src/fuck_data_brokers/data'
if ! git merge --quiet --no-edit -m "Merge upstream main $(git rev-parse --short upstream/main)" upstream/main; then
  echo "CONFLICT in these files. The merge was undone; resolve it by hand:" >&2
  git diff --name-only --diff-filter=U >&2
  git merge --abort
  exit 2
fi
if ! python3 -m unittest -q; then
  echo "The tests fail after the merge, so nothing was pushed. To drop the merge: git reset --hard $before" >&2
  exit 3
fi
if [ "${1:-}" != "--no-push" ]; then git push --quiet origin main; fi

echo "Fork main: $(git rev-parse HEAD)"
echo "Fork commits on top of upstream:"
git log --oneline --no-merges upstream/main..HEAD
