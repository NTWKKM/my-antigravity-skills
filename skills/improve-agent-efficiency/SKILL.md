---
name: improve-agent-efficiency
description: Audits Antigravity 2.0, IDE, and CLI conversation transcripts, validates rule/skill budgets, discovery manifests, hooks.json, mcp_config.json, and custom agents, measures API token burn and bootstrap significance, and deploys quad-layer remediations. Use when checking token burn, evaluating efficiency gains since a date, auditing command failures, polling loops, or hook denials across past sessions, or optimizing GEMINI.md, AGENTS.md, and hooks.json. Don't use for weekly scheduled quota/cold-start digests (use agy-system-governance) or public repo secret/manifest scanning (use public-repo-safety).
---

# Improve Agent Efficiency

This skill audits agent conversation histories in Antigravity (Antigravity 2.0, IDE, and CLI), detects execution friction and multi-turn retry loops, probes the live host environment and rule context budgets, evaluates comparative efficiency gains and token burn over time, and executes verified systemic remediations.

---

## Operational Modes

### Mode A: Status, Efficiency Gains & Token Burn Check (Read-Only)
Trigger when the user wants to inspect recent performance or verify whether previous rule/hook updates worked:
- *"Check our efficiency status and token burn over the last 24 hours."*
- *"Analyze our efficiency gains since yesterday."*
- *"Did our recent rule updates reduce command failures and token burn?"*

**Fast Execution Path:**
Run [`scripts/audit_trajectories.py`](scripts/audit_trajectories.py) with `--since <YYYY-MM-DD> --compare` targeting the session scratch directory (`<appDataDir>/brain/<conversation-id>/scratch`), report the comparative delta table directly to the user, and complete the turn without running host probes or modifying configurations.

**Analytical Guardrails (Anti-Hallucination Gate):**
1. **Bootstrap Significance Guard:** All rate metrics (`failure_rate`, `friction_loops`, `unmodified_overlap`, `unbounded_views`, `prompt_cache_hit`) and continuous token metrics (`median_tokens`, `api_context`, `api_input_tokens`) are tested at the **conversation level** using 1,000-resample non-parametric bootstrapping. Assign `IMPROVED` or `DRIFT` strictly when $N \ge 15$ per cohort and $0$ is outside the 95% CI; otherwise report `NEUTRAL`.
2. **Tail Variance & Turn Volume:** Treat `p90_tokens_per_conv` shifts as `NOISE` and always evaluate per-session token shifts alongside `turns_per_conv`.
3. **Unmodified Re-Reading vs Post-Edit Verification:** Use `unmodified_overlap_pct` (lines re-read within the same file modification epoch) rather than `gross_overlap_pct` (which includes legitimate post-edit inspection).
4. **Prompt Cache & API Ground Truth:** Elevate `api_tokens_ground_truth` (`cache_hit_rate_pct`, `fresh_input_per_conv`, `total_api_per_conv`) and its per-conversation calibration spread as primary cost truth.
5. **Prefer Full Transcripts:** Always inspect `transcript_full.jsonl` over `transcript.jsonl` to avoid truncated tool outputs (`"truncated_fields": ["content"]`).
6. **Benign Non-Zero Exits:** Zero-match searches (`rg`, `grep`, `findstr`, `diff` exit 1), TDD red-phase test runs, and pending `gh pr checks` (exit 8) are normal workflow signals, not command failures.
7. **Complete 4-Channel Customization Attribution:** Never declare a plugin, skill, MCP server, or subagent "unused" from a single channel or a top-N truncated list. Always inspect `customization_usage` across all 4 attribution channels (`skill_read`, `cli_or_script`, `mcp`, `agent`) with zero truncation and audit sessions excluded so CLI-backed plugins (`gdocs`, `gsheets`, `gdrive`, `coderabbit`, `firebase`, `9arm-skills`), plugin-owned MCP servers/agents, and low-frequency skills are accurately credited.
8. **Interactive vs Subagent Cohort Separation & Hook Denial Isolation:** By default, keep primary per-conversation metrics (`median_turns_per_conv`, `turns_per_conv`, token averages) and conversation-level bootstrap significance tests scoped to interactive sessions (`user_turns >= 1`) while inspecting `subagent_summary` and `total_api_tokens_including_subagents` for headless/spawned-agent spend (pass `--include-subagents` only when explicitly widening primary cohort metrics to merge headless sessions). Evaluate `PreToolUse` guard blocks via `hook_denials` (`total`, `per_100_tool_calls`, `by_guard`) separately from true runtime `failures`.

For the complete JSON output schema and statistical formulas, read [`references/metrics_and_schema.md`](references/metrics_and_schema.md).

---

### Mode B: Deep Friction Audit & Quad-Layer Remediation
Trigger when the user wants to identify recurring errors, eliminate multi-turn loops, or harden configurations:
- *"Audit my past sessions and optimize agent rules."*
- *"Check my command failure rate across past trajectories and update workspace AGENTS.md."*
- *"Probe my host environment and identify discrepancies in my agent configuration."*

**Full Remediation Path:** Execute Phases 0 through 5 below in order. Before adding any new rule to `GEMINI.md` or `AGENTS.md`, prove with transcript sampling that the friction is recurring and causes material waste (YAGNI), and prefer zero-token layers (host binaries, `hooks.json`) first.

---

## Operational Procedure

Resolve `<SkillDir>` to the directory containing this `SKILL.md` file, and set `<ScratchDir>` to `<appDataDir>/brain/<conversation-id>/scratch` so generated JSON reports never pollute the user's git working tree.

### Phase 0: Scoping & Discovery Gate

1. **Explicit Prompt Intent Check:**
   - If the user asks for a **status check, efficiency gains, or token burn**, run the **Mode A** fast path and stop after reporting:
     ```bash
     # macOS / Linux (POSIX)
     python3 "<SkillDir>/scripts/audit_trajectories.py" "<ScratchDir>" --since <YYYY-MM-DD> --compare
     ```
     ```pwsh
     # Windows (PowerShell)
     py -3 "<SkillDir>\scripts\audit_trajectories.py" "<ScratchDir>" --since <YYYY-MM-DD> --compare
     ```
   - If the user already specified a repository (`--repo <name>`) or date window (`--since <date>`), proceed directly to Phase 1.

2. **Rapid Inventory Discovery (< 2 seconds):**
   When invoked without scope arguments, run `--inventory-only`:
   ```bash
   python3 "<SkillDir>/scripts/audit_trajectories.py" "<ScratchDir>" --inventory-only
   ```
   Read `<ScratchDir>/trajectory_inventory.json` and call `ask_question` with discovered options:
   - **Repository Scope:**
     - `(Recommended) Current workspace only (<active_workspace>)`
     - `Top active repositories (<top_3_repos>)`
     - `Full system sweep (all repositories)`
   - **Time Window:**
     - `(Recommended) Recent history (last 14 days)`
     - `Medium history (last 30 days)`
     - `Full lifetime history`

### Phase 1: Execute Host Probe and Trajectory Mining

Run both [`scripts/probe_environment.py`](scripts/probe_environment.py) and [`scripts/audit_trajectories.py`](scripts/audit_trajectories.py) targeting `<ScratchDir>`:

```bash
# macOS / Linux (POSIX)
python3 "<SkillDir>/scripts/probe_environment.py" "<ScratchDir>" --workspace "<active_workspace>"
python3 "<SkillDir>/scripts/audit_trajectories.py" "<ScratchDir>" --since <YYYY-MM-DD> --repo <target_repo>
```

```pwsh
# Windows (PowerShell)
py -3 "<SkillDir>\scripts\probe_environment.py" "<ScratchDir>" --workspace "<active_workspace>"
py -3 "<SkillDir>\scripts\audit_trajectories.py" "<ScratchDir>" --since <YYYY-MM-DD> --repo <target_repo>
```

#### Supported Mining Flags (`audit_trajectories.py`)
- `--since YYYY-MM-DD` / `--until YYYY-MM-DD`: Bound the evaluation time window.
- `--baseline-since YYYY-MM-DD`: Bound the lower date of the baseline cohort in `--compare` mode (e.g. a 14-day pre-fix window instead of full history).
- `--compare`: Compare target window (`>= --since`) against baseline (`< --since`) with 1,000-iteration conversation-level bootstrap tests.
- `--conv <id1,id2>`: Audit only the specified conversation IDs (includes audit sessions automatically and emits a `per_conversation` breakdown).
- `--repo <keyword>` / `--exclude <name1,name2>` / `--exclude-conv <id1,id2>`: Filter by repository or conversation ID (applied before `--limit`).
- `--limit <N>` (default `100`) / `--all`: Cap evaluated conversations after repo filtering, or parse all sessions.
- `--include-audit-sessions`: Include meta/audit sessions (excluded by default).
- `--include-subagents`: Include subagent/headless sessions (`user_turns == 0`) in primary cohort metrics (default: separated into `subagent_summary` while keeping `total_api_tokens_including_subagents` intact).
- `--inventory-only`: Fast repository and date boundary discovery without parsing full transcripts.
- `--print-summary`: Stream structured JSON summary to stdout.

### Phase 2: Review Diagnostic Outputs

Inspect `<ScratchDir>/host_environment_probe.json` and `<ScratchDir>/trajectory_audit_summary.json` (see [`references/metrics_and_schema.md`](references/metrics_and_schema.md) for field definitions):

1. **Host, Rule Budget & Customization Findings (`host_environment_probe.json`):**
   - Check missing CLI tools (`rg`, `fd`, `jq`, `gh`, `uv`, `pnpm`, `agy`, runtimes), Antigravity 2.0/IDE/CLI surface directories, and stream encoding status.
   - Check `configuration_audit.discrepancies` (while keeping read-only upstream Marketplace notices in `marketplace_plugin_notes` separate) for dangling symlinks (`broken_customization_symlink`), false negatives, rule/skill/customization budget violations (`rule_file_over_24kb_cap` after expanding `@[label](path)` includes, `skill_body_over_24kb_cap`, `skill_name_folder_mismatch` across direct and versioned `skills/<package>/<version>/SKILL.md` plugin skills, `aggregate_rules_over_token_budget` across always-on rules while `model_decision`, `glob`, and `manual` triggers remain exempt, or `aggregate_customizations_over_token_budget` from the partial static estimate `estimated_customization_tokens` — note this omits exposed live MCP tool schemas and workflows), malformed modular `rules/*.md` frontmatter (`invalid_modular_rule_frontmatter` for missing/camelCase `trigger` or YAML-array `globs`), standalone `GEMINI.md`/`AGENTS.md` frontmatter keys beyond optional `description`/`summary` (`standalone_rule_frontmatter_unsupported`), `rules.json`/`agents.json`/`skills.json`/`plugins.json` and `.gemini/config.json` `personal_customization_dir` errors (`repo_gemini_config_error`, `invalid_personal_customization_dir`, `manifest_tilde_path_unsupported` on unexpanded `~user/...` paths while `~`/`~/` home-relative paths expand in `App v2.41.1+` / `CLI v1.5.30+`, `ignored_manifest_include_pattern` when `entries[].include_only` starts with `/` or contains `..`), `hooks.json` structural/matcher/plugin-path gaps (`legacy_only_hook_matcher`, `native_plugin_misplaced_hooks_json`, `plugin_hook_literal_plugin_root`, `deprecated_ephemeral_message_hook`, while supporting Agent Plugins 1.0/1.1 portable `hooks.json` `$schema`/`hooks` wrappers), ignored native plugin `mcp.json`/`.mcp.json` files (`ignored_plugin_mcp_file`), unsupported global/plugin/workspace `mcp_config.json` or Agent Plugins `mcp.json` `/sse`, `type: "sse"`, or `sseUrl`/`httpUrl` endpoints, invalid `mcpServers` types or surrogate names (`invalid_mcp_servers_field`, `invalid_mcp_server_name`), or `${PLUGIN_ROOT}` in native MCP `command` (`plugin_mcp_unsupported_command_placeholder`), malformed `sidecars/*/sidecar.json` configs (`sidecar_json_parse_error`, `invalid_sidecar_config`, `unsupported_sidecar_builtin`, `missing_sidecar_command_binary`), and local custom `agents/*.md` or `agents/*/agent.md` tool name conflicts.
2. **High-Friction Incident Chains & Antigravity 2.0 Telemetry (`trajectory_audit_summary.json`):**
   - Inspect `high_friction_incidents` where `retry_count >= 1`, `resolved: false`, or `intervening_file_writes` is non-empty.
   - Check `missing_dependency_details.by_repo`, `inline_failures_by_class`, `polling_loops` (consecutive `manage_task(Action="status")` polls), `async_command_hygiene` (background commands missing `NotificationTimeoutSeconds`), `hook_overwrites`, and `orchestration_telemetry` (`invoke_subagent` `Model`/`Workspace` mix, `run_workflow`, `swarm`).

### Phase 3: Targeted Forensic Sampling

For recurring incident categories, sample the raw conversation log:
1. Take `conversation_id` and `initial_step` from the incident entry.
2. Locate `<appDataDir>/brain/<conversation_id>/.system_generated/logs/transcript_full.jsonl` (fallback to `transcript.jsonl` only if `transcript_full.jsonl` is absent).
3. Use bounded `read_file` (`StartLine` / `EndLine` or `ByteOffset` around `initial_step`) to verify the exact command, stderr traceback, and recovery action.

### Phase 4: Quad-Layer Remediation Deployment

Consult [`references/remediation_patterns.md`](references/remediation_patterns.md) and apply fixes starting from the lowest-token layer. For global `~/.gemini/config/` edits that have not already been approved, follow the `/learn` gate: draft a `learning_proposal.md` artifact with `RequestFeedback: true`, **stop and wait for explicit user approval**, and apply global edits only after approval is granted (already-approved edits may proceed directly):

1. **Layer 1 — Host Tooling & Antigravity 2.0 Settings (Zero Token Cost):**
   - Install missing CLI binaries requested by agents (`brew install <pkg>`, `winget install --id <Id>`).
   - Set persistent UTF-8 stream variables (`PYTHONIOENCODING=utf-8`).
   - Align Antigravity 2.0 Permission Presets (`Request Review` [consolidated default in `v2.39.0+`, running sandboxed commands when available], `Auto`, or `Turbo`; Enterprise `Require Review` / `Proceed in Sandbox` / `Always Proceed`; CLI `agentMode`: `auto` / `default` / `accept-edits` / `plan` + `toolPermission`: `request-review` / `proceed-in-sandbox` / `strict` / `always-proceed`), `Workspace Trust` (`v2.43.0+` — untrusted folders run in `Restricted Mode`, blocking repository-level `mcp_config.json`, `hooks.json`, workspace custom agents, workflows, and executable plugin components until all project folders are trusted), `Terminal Sandbox`, `Non-Workspace File Access`, and `action(target)` Deny/Ask/Allow `Permission Grants`.
2. **Layer 2 — Deterministic Lifecycle Hooks (`hooks.json` — Zero Token Cost):**
   - Use `PreToolUse` (`matcher: "run_command"`) to deterministically gate (`"decision"`: `"deny"`, `"allow"`, `"auto_approve"`, `"ask"`, `"force_ask"`, or `"deny_unless_prior_grant"`) or rewrite (`{"decision": "allow", "overwrite": {"CommandLine": "..."}}`) recurring command mistakes.
   - Use `PostToolUse` (`matcher: "edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file"`) for automatic formatting/linting across Antigravity 2.0 and legacy surfaces, and use `overwriteResult` (`App v2.38.0+` / `CLI v1.5.21+`) when redacting or replacing tool outputs before the model reads them.
   - Use `SessionStart` for one-time startup context rather than `PreInvocation` `systemMessage` (which persists across turns; use `metadata.user_markdown` for zero-model-token UI notices, `errorMessage` + `"terminationBehavior": "terminate"` for prompt blocks, and avoid deprecated `ephemeralMessage`), check `continuationActive` in `Stop` hooks to prevent continuation loops, and place native plugin hooks at `<plugin_dir>/hooks.json` referencing bundled scripts via relative `./scripts/...` paths (using `$PLUGIN_DATA` from the shell environment rather than literal `${PLUGIN_ROOT}`).
3. **Layer 3 — Global Rules & Skills (`~/.gemini/config/GEMINI.md` [with optional `AGENTS.md`], `rules/*.md` & `skills/`):**
   - Consolidating global always-on standards into a single `~/.gemini/config/GEMINI.md` (with global `AGENTS.md` optional, since both load unconditionally into the shared `20,000`-token `defaultRulesBudget`) is recommended so `<repo_root>/AGENTS.md` cleanly owns project-level overrides. Fix false binary claims, repair broken symlinks, keep standalone `GEMINI.md`/`AGENTS.md` free of `trigger`/`globs` frontmatter (only optional `description`/`summary` are recognized), declare valid lowercase `trigger` (`always_on | model_decision | glob | manual`) with comma-separated `globs` in `rules/*.md`, and verify that every rule file stays within **`24,000` bytes** (`<= 24,000`), always-on rules remain within **`20,000` tokens** (`<= 20,000`), static skill/agent/MCP metadata (`estimated_customization_tokens`) stays well below the shared **`20,000`-token customization budget** (use concise descriptions, `disable-model-invocation: true` for manual-only skills, and verify live MCP tool schemas/workflows at runtime), and preloaded `SKILL.md` Markdown bodies stay `<= 24,000` bytes across both direct `skills/<name>/SKILL.md` and versioned `skills/<package>/<version>/SKILL.md` (`stable` or SemVer) layouts.
4. **Layer 4 — Workspace Customizations (`<repo_root>/AGENTS.md` & `.agents/`, across `.git` and Jujutsu `.jj` roots):**
   - Codify repo-specific runtime pinning (`uv run`, `pnpm`), `PYTHONPATH`, build/test commands, pre-build process cleanup, and `.agents/skills.json`, `.agents/rules.json`, `.agents/agents.json`, `.agents/plugins.json`, `.agents/mcp_config.json`, or `.agents/hooks.json` (supporting `~`/`~/` home-relative paths in `App v2.41.1+` / `CLI v1.5.30+`, relative subpaths without leading `/` or `..` in `entries[].include_only`, and raw path suffixes or `/`-prefixed segment-anchored suffixes in `exclude` and `inherits[].include_only`) from [`references/remediation_patterns.md`](references/remediation_patterns.md).

### Phase 5: Verification Gate

Verify every applied change before finishing the turn:
1. **Host Binaries:** Run `<binary> --version` and confirm exit code `0`.
2. **Rule Budgets & Hooks:** Re-run `probe_environment.py "<ScratchDir>" --workspace "<workspace>"` separately for every directly modified workspace in Phase 4 and—when global rules were edited—for every workspace in the audit scope (each run accepts only one `--workspace`); run `probe_environment.py "<ScratchDir>"` without `--workspace` only when no workspace is in scope. For each probe, confirm `discrepancies` is empty, `rule_totals_incomplete` is `false`, and all rule files are `<= 24,000` expanded bytes (treat `estimated_customization_tokens` as a partial static estimate rather than an exact bound—when verifying changes intended to prevent customization budget eviction, inspect Antigravity's runtime Customizations token readout directly).
3. **Workspace Commands:** Execute the target repository's test/lint commands to confirm zero regression.
4. **Report:** Present the comparative metrics, root-cause incident trace, and verified remediations to the user.
