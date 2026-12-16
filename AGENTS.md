Repository synchronisation and preservation of work

Before performing any edits:

Inspect the current branch using git branch --show-current.

Inspect the working tree using git status --short --branch.

Preserve all existing tracked and untracked changes, including changes made during previous tasks, sessions or by other agents.

Continue working from the current repository state.

When remote synchronisation is explicitly requested:

Use git fetch origin to update remote tracking references.

Inspect differences between the local branch and its upstream branch.

If the working tree contains uncommitted changes or branches have diverged, report the situation before attempting integration.

Only perform a fast-forward update when appropriate and authorised.

Never automatically reset, clean, restore, stash, rebase or otherwise discard existing work.

Do not require the repository to match origin/main before development.

Do not switch branches or recreate worktrees simply because a new task has started.

Never commit, push, merge or publish changes without explicit authorisation.

These rules apply across all tasks and conversations, including repository onboarding, context compaction, agent handovers and interrupted task recovery.

UI screenshots should be captured via Playwright (headless) and attached as an artifact.
For environemnts where browser_container (or equivalent) is unavailable, a static layout screenshot should be generated using scripts/capture-ui.mjs.
