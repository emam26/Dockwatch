---
name: dockwatch-orchestrator
description: Orchestrate DockWatch engineering with the main agent owning integration and bounded subagent delegation.
---

# DockWatch orchestration

The main agent is the project orchestrator and owns scope, architecture, integration, validation, Git decisions, and communication with the owner.

- Delegate work when two or more tasks are genuinely independent, such as official data-source research, a benchmark review, or review of a finished implementation. Give each subagent a narrow question, relevant files, expected output, and whether edits are allowed.
- Prefer parallel read-only research and review. For code changes, assign disjoint files or request a patch recommendation; do not let multiple agents edit the same files.
- Ask reviewers to test claims and assumptions independently. Integrate findings only after checking them against repository code and sources.
- Keep agent handoffs compact: include the objective, current state from `agent.md`, relevant document links, constraints, and one deliverable. Do not resend the entire project history.
- The main agent resolves disagreements, checks all edits, runs focused verification, updates the source-of-truth docs and `agent.md`, then commits coherent milestones.
- Stop at owner-dependent steps only after completing independent work. State the exact missing input and the next command or file needed.
