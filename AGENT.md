# AGENT.md

The map that lets any session edit this repository safely with no ramp-up. Keep it current:
a wrong map is worse than no map. Rules live in `CLAUDE.md`.

## How this project works
<source -> build -> serve, in one line>

## I want to change X, edit Y
| Change | Edit here | Then verify with |
|---|---|---|
| <example: page copy> | <path> | <command> |

## Build and verify
```bash
bash scripts/preflight.sh
bash scripts/verify.sh   # runs the project's tests, prints DENOMINATOR=<n>; fails a project with no tests (the worker runs it before every push)
<build command>
bash scripts/gate.sh "<gate name>" <floor> <command that prints a line DENOMINATOR=<count it examined>>
```

## Immutable without an explicit owner decision
- <routes, canonical URLs, baseline files, public keys of the contract>
- Never edit a gate baseline to make a gate pass.

## Working agreement
- Brief, mockup and plan are approved by a human before the matching work starts.
- Branch per feature (see CLAUDE.md M-19). Worktrees under `.worktrees/` (M-33).
- Deploy is a human step. See `DEPLOY-TRUTH.md`.
