# Planification documentation of Assistant

This directory holds the project's planning docs. Each plan prepares the TODOs for a given area of implementation.

## Git policy

Only this file (`plans/README.md`) is tracked in git. Every other `*.md` under `.assistant/` — including the plans below — is a local reference doc and is git-ignored.

## Plan handling

While active, a plan is a working item on the stack, tackled according to user preferences. Once obsolete, it should be achived in `./.assistant/plans/archives/`. If no more related TODOs remain abd the plan is considered completed, is achived and was created a long time ago, it can transhed (using trash-cli or similar not direct rm from disk) with user consent.

## Plans

### Shell (`plans/shell/`)

| Plan | Focus |
|---|---|
| [`plan-fixes-urgents-shell.md`](shell/plan-fixes-urgents-shell.md) | Urgent UX fixes in `shell.py` (TTS intro, traceback, reasoning) |
| [`plan-td-ui.md`](shell/plan-td-ui.md) | Machine interface (docstrings) for the shell user module |

### Model (`plans/model/`)

| Plan | Focus |
|---|---|
| [`model-gradient-config-agent-selector.md`](model/model-gradient-config-agent-selector.md) | Ordered model gradient by speed, wired into config, wizard and agent selection |

### Traces (`plans/traces/`)

| Plan | Focus |
|---|---|
| [`chantier-traces-memoire.md`](traces/chantier-traces-memoire.md) | Big-bang: traces v2 (SQLite), memory, environment index |
| [`wizard-curation-traces.md`](traces/wizard-curation-traces.md) | Interactive `traces curate` wizard — completes the chantier |

### Meta (`plans/meta/`)

| Plan | Focus |
|---|---|
| [`neo-meta-shell.md`](meta/neo-meta-shell.md) | Exploration of shell behaviour and efficient orchestration |
