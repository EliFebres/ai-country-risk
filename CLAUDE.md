# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Git branches

The repository uses three kinds of branch:

- **`main`** is protected. Never commit or push to it directly; it only receives merges from `testing`.
- **`testing`** is the integration branch. Everyday work and small changes are committed here.
- **Task branches** (`frontend-redesign`, `backend-update`, a `fix-...` branch, and so on) are cut from `testing` for a major task, merged back into `testing` when the task is done, and then deleted, both locally and on the remote.

Rules of thumb:

- Create a task branch only for a major piece of work (a redesign, a backend update, a large fix). Do not create a branch for every small change; commit those straight to `testing`.
- Always branch from `testing`, never from `main` or from another task branch.
- Name a task branch after the task, in lower-case kebab-case.
- When a task branch has been merged into `testing`, delete it. Leftover merged branches should not pile up.
- Changes reach `main` only by merging `testing` into it.
