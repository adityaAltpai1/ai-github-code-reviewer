# Git Guardian stage-time file check

This local check validates staged paths immediately after the Git index changes.
If a staged path is outside the active developer's allow-list, the hook removes
that path from the index and leaves the working file untouched.

Git's `post-index-change` event runs after staging. It cannot cancel the original
`git add` process, so the command may still print success even though Guardian
has immediately unstaged a rejected path. Commit and push hooks are still needed
to prevent bypasses and to validate outgoing commit ranges.

## Per-developer setup

1. Copy `assignments.example.json` to `assignments.json`.
2. Set `active_developer` to the developer's configured GitHub username.
3. Keep only the assignment data needed for this local checkout if desired.
4. From the repository root, run:

   ```powershell
   .\ai-agent\venv\Scripts\python.exe .\ai-agent\git_guardian\stage_guard.py
   .\ai-agent\git_guardian\install_hook.ps1
   ```

The install script copies the tracked hook into this checkout's `.git/hooks`.
The local assignment file is ignored by Git.

## Expected behavior

- A file in the active developer's allow-list stays staged.
- A file assigned to the other developer is unstaged with that module and owner
  named in the message.
- An unassigned file is unstaged with an outside-module message.
- A missing or invalid assignment config clears staged paths and reports that the
  check failed closed.

This hook is a local convenience and can be disabled or bypassed. GitHub rulesets
and a required server-side pull-request check are needed for authoritative
enforcement.
