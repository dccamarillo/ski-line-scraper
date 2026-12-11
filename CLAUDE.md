# ski-line-scraper

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues on dccamarillo/ski-line-scraper (via `gh`). See `docs/agents/issue-tracker.md`.

### Subagents

The `subagent` tool comes from `.pi/extensions/subagent/`, a copy of pi's bundled example. Agents (`scout`, `planner`, `reviewer`, `worker`) live in `.pi/agents/`, so always pass `agentScope: "project"`. They have no pinned model and inherit the session's model. Use parallel mode for the two `code-review` axes. The extension is modified locally so project agents run without a confirmation prompt (`confirmProjectAgents` defaults to `false`).

### Domain docs

Single-context: one root `GLOSSARY.md` and `docs/adr/`. See `docs/agents/domain.md`.
