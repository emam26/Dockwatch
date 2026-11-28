---
name: dockwatch-efficient-development
description: Work on DockWatch without repeating repository research or loading large documents unnecessarily.
---

# DockWatch efficient development

Use for implementation, debugging, or maintenance in this repository.

1. Read `AGENTS.md` and the compact status in `agent.md`. Follow links only to the document relevant to the current task.
2. Search the code and docs for existing decisions, APIs, commands, and prior validation before rediscovering them. Read focused sections with `rg` or line ranges, not whole long files.
3. Keep each fact in one source of truth: dataset details in `docs/DATASET.md`, benchmark rules in `docs/BENCHMARK.md`, owner blockers in `docs/MANUAL_ACTIONS.md`, and current milestone status in `agent.md`.
4. Update the owning document when a fact changes. Link to it elsewhere instead of copying the same explanation.
5. Prefer a small code change and targeted verification. Do not rerun successful expensive work unless its inputs or code changed.
6. Before handoff, update `agent.md` with completed work, evidence, active blocker, and the next concrete step. Keep it short and omit transient implementation narration.
