---
name: commit
description: Run the checks, commit, push, and open a pull request to dev. Use for every commit in this repository, or when the user types /commit.
---

# Commit

If the user gave a message after `/commit`, use it. Otherwise write one from the changes.

1. **Check where you are.** `git status` and `git branch --show-current`. If you're on `dev` or `main`, move the work to a new worktree first (see Branch Isolation in `CLAUDE.md`).

2. **Run the checks.**

   ```bash
   uv run python scripts/ci_check_local.py --fix
   ```

   Fix what still fails at its cause, then run them again until they all pass. Don't suppress a warning to get through. If a failure has nothing to do with your change, say so.

3. **Run the smoke test** if you changed Docker, migrations, queries, or the worker and Docker is running: `python3 scripts/smoke_test.py`. If you can't, say in the PR that only CI ran it.

4. **Commit.** Stage the files you changed by name, and check `git diff --cached` for secrets and leftovers. Use a Conventional Commits message: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, or `chore:`.

5. **Push and open the PR.**

   ```bash
   git push -u origin HEAD
   gh pr create --base dev
   ```

   The body says what changes and why, how it was tested and what wasn't, and ends with a "How to verify" section: what to do in the app, and what should happen.

6. **Watch CI** with `gh pr checks --watch`, and fix what fails.

7. **Report** the PR link, what changed, and anything left untested.

Never force-push, amend a pushed commit, or merge the PR unless the user asks.
