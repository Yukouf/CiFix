---
name: cifix
description: "Repair a failed CI pipeline, human approves the fix."
version: 1.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [DevOps, CI, GitHub-Actions]
---

# cifix

Finds a fix for a failed CI run in an isolated Docker sandbox, with a local model.

## When to Use

- "La CI est cassée", "répare le pipeline", "why did the GitHub Actions run fail?"

## Procedure

1. Find the repository path and the exact command that fails. It is in `.github/workflows/*.yml`. If unsure, ask.
2. Run with the terminal tool (it can take several minutes):

       {{CIFIX}} fix --repo "<path>" --run last --cmd "<failing command>"

   If dependencies are needed, add `--setup "pip install -r requirements.txt pytest"`.
   For a project that is not Python, add `--image <docker image>`.
   Without GitHub, remove `--run last`: the current commit is tested.
3. Read the `rapport.md` file shown at the end. Summarize it in simple French: cause, fix, tests, warnings.
4. Give the user the `approve` command printed by the tool, so they run it themselves.

## Rules

- NEVER run `approve`. Only the human does, in their own terminal.
- Never edit the repository, the tests or the CI files yourself to make the run pass.
- If the status is "NON RÉSOLU", say so plainly. Do not invent a fix.
- Report every "Attention" line of the report.

## Verification

Exit code 0: fix ready for review. 2: no fix found. 1: environment error (Docker, Ollama, git).
