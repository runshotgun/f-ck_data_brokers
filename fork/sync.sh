#!/bin/sh
# Brings this fork level with upstream: merges upstream main into the fork's main, runs the tests, and pushes only
# when the merge is clean and the tests pass. A conflict stops and names the files, so a person resolves it; nothing
# is guessed. A merge, not a rebase: every commit an installed copy or a Docker image pins stays on main.
# It starts from the fork's main on GitHub only, so it never pushes a local commit that skipped a pull request.
# Usage: fork/sync.sh [--no-push]   (--no-push: a dry run; it merges and tests, then undoes the merge)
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
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
  echo "Local main has commits that are not on the fork's main on GitHub:" >&2
  git log --oneline origin/main..HEAD >&2
  echo "A fix goes in through a pull request. To drop them: git reset --hard origin/main" >&2
  exit 1
fi
before=$(git rev-parse HEAD)
# One owner for the clean-up: every exit before the push (a conflict, failed tests, a dry run, an error) puts main back
# where GitHub has it, so local main never holds a merge that skipped the tests or a pull request. A hard reset also ends
# a merge left in conflict; it is the only command here, as under "set -e" a failed first command would end the trap.
trap 'git reset --quiet --hard "$before"' EXIT
if git merge-base --is-ancestor upstream/main HEAD; then
  echo "Already level with upstream $(git rev-parse --short upstream/main)."
  exit 0
fi

echo "Upstream code changes since the last sync (the broker lists are left out; read these before you deploy):"
# Only the lists are left out: data/learned.json holds reply rules, which change what the tool does with mail.
git diff --stat "$before"...upstream/main -- . ':(exclude)src/fuck_data_brokers/data/brokers.json' \
  ':(exclude)src/fuck_data_brokers/data/more_brokers.json' ':(exclude)src/fuck_data_brokers/data/platforms.json'
if ! git merge --quiet --no-edit -m "Merge upstream main $(git rev-parse --short upstream/main)" upstream/main; then
  echo "CONFLICT in these files. The merge was undone; resolve it by hand:" >&2
  git diff --name-only --diff-filter=U >&2
  exit 2
fi
if ! python3 -m unittest -q; then
  echo "The tests fail after the merge, so nothing was pushed and the merge was undone." >&2
  echo "To fix it: merge upstream/main on a branch, fix the tests there, and open a pull request." >&2
  exit 3
fi
if [ "${1:-}" = "--no-push" ]; then
  echo "Dry run: the merge is clean and the tests pass. Nothing was pushed, and the merge was undone."
  exit 0
fi
git push --quiet origin main
trap - EXIT  # pushed: main and GitHub hold the merge

echo "Fork main: $(git rev-parse HEAD)"
echo "Fork commits on top of upstream:"
git log --oneline --no-merges upstream/main..HEAD
