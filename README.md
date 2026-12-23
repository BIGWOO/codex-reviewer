<div align="center">

<img src="assets/codex-reviewer-cover.png" alt="Codex Reviewer v3 · GPT-6.3 Astra · Recheck findings 1 and 3" width="100%" />

# Codex Reviewer

**English** · [繁體中文](README.zh-TW.md)<br />
[Screenshots](#walkthrough) · [Try the demo](#demo) · [Install or upgrade](#upgrade) · [Quick start](#quick-start) · [Presets](#presets) · [Documentation](#documentation)

</div>

## Understand the bug. Choose what to fix.

- **Pick the fixes you want.** Leave the rest unchecked and preview the request before sending it.
- **See the impact in plain language.** Find out who runs into the bug, what triggers it, and what goes wrong.
- **Know what to fix first.** Each finding shows its priority, a suggested fix, and a way to check the result.
- **Inspect the evidence.** Click “Show example” to see the scenario, then “Show evidence” to check the file and line number.
- **Recheck by finding number.** See which fixes worked, which issues remain, and where you still need evidence.

Independent, read-only code review with `gpt-6.3-astra`. The standalone Codex CLI needs no Node.js or npm for everyday reviews.

[![Release](https://img.shields.io/github/v/release/BIGWOO/codex-reviewer?style=flat-square&color=79C9AD&label=release)](https://github.com/BIGWOO/codex-reviewer/releases)
[![Tests](https://img.shields.io/github/actions/workflow/status/BIGWOO/codex-reviewer/test.yml?branch=main&style=flat-square&label=tests)](https://github.com/BIGWOO/codex-reviewer/actions/workflows/test.yml)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-343B43?style=flat-square)
![Codex CLI 0.177.3+](https://img.shields.io/badge/Codex_CLI-0.177.3%2B-343B43?style=flat-square)

<a id="upgrade"></a>

### Ask your agent to install or upgrade

Paste this into the environment where you run reviews. Windows and WSL have separate installations.

```text
Install or upgrade BIGWOO/codex-reviewer to the latest stable release. Identify my OS and current skill directory.
Check Git and Python 3.10+. Install missing prerequisites from official sources at user level only.
Download install.py from https://github.com/BIGWOO/codex-reviewer/releases/latest into a new temporary directory.
Verify its SHA-256 against the release, then run Python with -I -B -S <full installer path> --migrate --ensure-cli.
Keep backups, existing tools and login settings. Stop and explain if you find separate copies or local edits,
or if you need administrator access or my login. Report the release, commit, paths, CLI source, doctor and dry run.
Do not run a model review.
```

[Manual setup](#install) · [Latest release](https://github.com/BIGWOO/codex-reviewer/releases/latest)

<a id="walkthrough"></a>

### 1. Why do two lattes cost the same as one?

A customer changes the quantity from one to two. The subtotal stays at **$5** when it should be **$10**. Expand **R1 (P1 Important)** to see why. Line 2 of `cart.py` returns the price of one cup without multiplying by the quantity.

![Light review showing the missing quantity calculation, an example with two lattes, and the source line](assets/review-findings-en.png)

### 2. Fix the total and the receipt this time

**R identifies a finding. P shows its priority.** R2 and R3 both have priority P2. Select R1 (P1 Important) and R3 (P2 Suggested fix), then click **Preview selected fixes**. The draft shows how to verify each change and leaves the delivery fee issue (R2) out.

![Light preview with the subtotal and receipt selected and the delivery fee left unchecked](assets/review-handoff-en.png)

In supported apps, send the request after checking the draft. Offline, paste the last paragraph into the original chat or say “Fix only R1 and R3.” Previewing never changes your files. The agent checks file versions before editing. A fix request does not authorize a commit, push, or deployment.

### 3. Check the results against the original numbers

The recheck keeps **R1 (P1 Important)** and **R3 (P2 Suggested fix)**. Checkout now charges $10 for two lattes, and the receipt shows both cups. “0 findings” applies only to this recheck. R2 is still open.

![Light recheck report confirming fixes for R1 and R3 and keeping the delivery fee issue open](assets/review-recheck-en.png)

*These screenshots come from the offline report. The coffee shop is fictional, and both review passes use simulated replies. The English demo uses translated labels. Regular reports default to Traditional Chinese.*

<details>
<summary>What happens when the review is clean or evidence is missing?</summary>

A clean review or successful recheck with sufficient evidence can include a short note about what improved. Reopening the report keeps the same note without another model call.

If one location cannot be verified, the report keeps the other findings and their original numbers. You can still read them, but the review cannot pass the gate.

</details>

<a id="demo"></a>

## Try it locally without signing in

In this repository, run the following with Python 3.10+ and Git. Open both paths in a browser to compare the interactive report and the sample recheck. The demo makes no model calls. The English files are in `en/` and the Traditional Chinese files are in the output directory.

```bash
OUT="$(mktemp -d)"
python3 -m tests.demo "$OUT"
printf '%s\n' "$OUT/en/demo.html" "$OUT/en/recheck.html"
```

<a id="why-install"></a>

<details>
<summary><strong>How does this fit with the official Codex review?</strong></summary>

This community project wraps the [official CLI](https://learn.chatgpt.com/docs/codex/cli). It adds numbered findings, offline reports, scope and evidence checks, and a formal gate for automation. Native mode keeps the built-in review criteria. Installing the skill does not enable automatic GitHub reviews.

Reviews use your configured model service and account allowance. Read-only access protects the working tree. The code you submit still goes to the model service, and a review cannot replace tests.

</details>

<a id="install"></a>

## Install

You need **Python 3.10+, Git, stable Codex CLI 0.177.3+**, and a signed-in account with access to `gpt-6.3-astra`.

**The standalone CLI needs no Node.js or npm for everyday reviews.** The helper checks non-npm installations first, even when a newer npm launcher appears earlier on PATH. If none qualify, it tries npm installations. Use `--codex-bin` to select a specific executable. Installation and updates are opt-in.

### Install or update manually

Download [install.py](https://github.com/BIGWOO/codex-reviewer/releases/latest/download/install.py) into a new temporary directory and compare its SHA-256 with the [release asset](https://github.com/BIGWOO/codex-reviewer/releases/latest). From that directory, run:

```bash
# macOS / Linux / WSL
python3 -I -B -S ./install.py --migrate --ensure-cli
```

```powershell
# Windows PowerShell
py -3 -I -B -S .\install.py --migrate --ensure-cli
```

The installer targets its own release tag. Download a fresh copy for each upgrade. It checks for an existing install under `~/.agents/skills` and `~/.codex/skills`, including a custom `CODEX_HOME`. Clean Git checkouts on `main` can fast-forward. `--migrate` backs up recognized manual copies outside the skills directory before replacing them. Separate installations and local edits require your attention.

`--ensure-cli` runs the official user installer only when no compatible non-npm CLI is available. It may update your user PATH. For a local path and Git check only, add `--dry-run`. Open a new chat after setup and check the loaded skill path. Examples below use the default location for fresh installs.

### Check your environment

```bash
SKILL_DIR="$HOME/.agents/skills/codex-reviewer"
python3 "$SKILL_DIR/scripts/codex_review.py" doctor
```

`doctor` checks the CLI, configuration, stored credentials, and model catalog without running a model review. Valid stored credentials do not prove remote model access.

Use `$codex-reviewer` in your next Codex message. If your host only discovers skills under `~/.codex/skills`, use the compatibility setup below.

<details>
<summary><strong>Host only reads ~/.codex/skills?</strong></summary>

On macOS/Linux, link the same installation into the host's skills directory. Only create the link if the destination does not exist; inspect an existing installation or link first.

```bash
mkdir -p "$HOME/.codex/skills"
ln -s "$HOME/.agents/skills/codex-reviewer" \
  "$HOME/.codex/skills/codex-reviewer"
```

For Windows paths and process management, see the [user guide](references/usage-guide.md#windows-執行相容性) (Traditional Chinese).

</details>

<a id="quick-start"></a>

## Run your first review

### In Codex, say what you want reviewed

```text
$codex-reviewer Review my uncommitted changes with the standard preset.
Report only actionable, evidence-backed issues introduced by this change.
Do not modify files.
```

Or target a branch or a focused change:

```text
$codex-reviewer Compare this branch against main.
Focus on compatibility and edge cases.
```

```text
$codex-reviewer Review only the payment-flow changes with the deep preset.
```

The skill selects a suitable mode such as bounded or structured review. Shared criteria prioritize side effects, compatibility, edge cases, performance, and security.

### In your terminal, save the result

Run this from the project you want to review. Save the report outside that project so the next review doesn't include it.

```bash
REVIEW="$HOME/.agents/skills/codex-reviewer/scripts/codex_review.py"
OUT="$(mktemp -d)"
python3 "$REVIEW" review --markdown \
  --result-json "$OUT/result.json" --report-html "$OUT/review.html"
```

The default covers staged, unstaged, and untracked changes. Use `--base main` for a branch diff or `--commit HEAD` for one commit. Add `--dry-run --no-update-check` to preview the command without running a model review.

| Task | Arguments after `python3 "$REVIEW"` |
|---|---|
| Rebuild a saved report offline | `report --previous "$OUT/result.json" --report-html "$OUT/review.html"` |
| Check the original locations | `locate --previous "$OUT/result.json" --select R1,R3` |
| Recheck selected files after editing, before committing | `recheck --previous "$OUT/result.json" --select R1,R3 --result-json "$OUT/recheck.json" --markdown` |

Source excerpts are opt-in with `--include-source`. Check filenames, evidence, and code before sharing a report. A recheck includes the uncommitted changes in the selected files. It preserves the original verdict and cannot clear the full review gate.

<a id="presets"></a>

## Pick the review depth

**Start with `standard`.** Use `deep` for complex or high-value changes and `quick` for initial triage.

| Preset | Model | Reasoning | Best for |
|---|---|---|---|
| `quick` | GPT-6.3 Astra | `medium` | Initial triage, not a formal quality gate |
| **`standard`** | **GPT-6.3 Astra** | **`high`** | **Everyday review; the default** |
| `deep` | GPT-6.3 Astra | `xhigh` | Complex or high-value changes |
| `ultra` | GPT-6.3 Astra | `ultra` | Explicit opt-in to generic review with delegation |

All presets use `gpt-6.3-astra` and validate capabilities against the model catalog. If the model or required reasoning level is unavailable, the helper reports the reason instead of silently switching models. The helper rejects other models even when explicitly requested. Bounded reviews accept only `standard` and `deep`.

All reviews disable hooks. Ordinary reviews prohibit delegation; only generic `ultra` permits it, with an agent concurrency limit of 2. Native and bounded modes do not support ultra.

<details>
<summary><strong>Advanced catalog, max, and context limits</strong></summary>

The helper first tries to refresh the catalog. A bundled catalog may be used with a warning if refresh fails, but it does not guarantee account access. `--full-context` restores plugins/apps only; it does not change hooks or delegation restrictions.

`max` is not a preset. Explicit `--reasoning-effort max` requires a fully sized, single-repository scope of at most 15 changed files and 1,200 changed lines. `--allow-large-diff` cannot bypass that limit.

</details>

<a id="modes"></a>

## Choose the right mode

| Goal | Mode |
|---|---|
| Interactive report and JSON findings | `review` or `structured-review` |
| Selected code and evidence only, with no reviewer tools | `bounded` or `bounded-review` |
| Official Codex review rubric | `native-review` |
| Custom criteria or security, performance, and architecture checks | `custom`, `security`, `performance`, `architecture`, and other generic modes |
| Environment and installation checks | `doctor` |

Native mode uses the official rubric; it cannot apply the same custom prompt, output schema, images, or live search. See [mode and operation details](references/operation-details.md) (Traditional Chinese).

<a id="bounded-review-contract"></a>

### Bounded Review Contract

Your main agent runs the necessary tests first, then packages the exact code scope and actual check results. The reviewer receives only that packet and does not rerun tests. Missing evidence is reported as a gap.

<details>
<summary><strong>Minimal scope, evidence, and command example</strong></summary>

`/tmp/review-scope.json`:

```json
{
  "version": 1,
  "kind": "commit_snapshot",
  "commit": "HEAD",
  "files": [
    {"path": "src/example.ts", "ranges": [{"start": 1, "end": 40}]}
  ]
}
```

The file and range must exist at that commit. `commit_diff` and `uncommitted_diff` are also supported.

`/tmp/review-evidence.json` is optional. Record only checks you actually performed:

```json
{
  "version": 1,
  "checks": [
    {"name": "targeted tests", "status": "not_run"}
  ]
}
```

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" bounded-review \
  --cd /path/to/your/repo \
  --bounded-scope /tmp/review-scope.json \
  --evidence-json /tmp/review-evidence.json \
  --preset standard \
  --enforce-gate \
  --result-json /tmp/codex-bounded-result.json
```

Scope and evidence use strict validation; bounded mode enforces zero tools. See the [full bounded contract](references/usage-guide.md#bounded-review-contract) (Traditional Chinese) for limits and supported fields.

</details>

<a id="gate"></a>

## Read the result, then verify it

A finding should explain its trigger, impact, and minimal code evidence. Your main agent verifies it and either fixes it within your authorization or records why it was not adopted.

| Gate | Meaning | Exit code with `--enforce-gate` |
|---|---|---|
| `passed` | Correct verdict with sufficient evidence and no findings | `0` |
| `passed_with_warnings` | Only P3 findings, with sufficient evidence and a correct verdict | `0` |
| `blocked` | One or more P0–P2 findings | `2` |
| Failed / inconclusive | Timeout, cancellation, policy violation, or no valid terminal result | `1`; cancellation uses dedicated exit codes |

Keep the original reviewer result. Declining a finding does not turn a `blocked` gate into a pass. Reviews do not replace tests.

<a id="documentation"></a>

## Documentation

The detailed guides are in Traditional Chinese. Only developers running browser tests or refreshing the screenshots need [the local Playwright setup](README.zh-TW.md#開發者選用的介面測試).

| Document | What you will find |
|---|---|
| [User guide](references/usage-guide.md) | CLI updates, binary selection, options, cross-repo scopes, custom schemas, and platform limits |
| [Mode and operation details](references/operation-details.md) | Mode selection and execution controls |
| [CLI compatibility reference](references/codex_cli_reference.md) | Official sources, capability checks, profiles, and full diagnostics |
| [Prompt examples](references/example_prompts.md) | Custom review criteria |
| [Skill instructions](SKILL.md) | Agent workflow, invocation boundaries, and gate handling |
| [v261001 release notes — English](references/releases/v261001.en.md) | Changes and the exact validation scope |
| [Published v261001 release](https://github.com/BIGWOO/codex-reviewer/releases/tag/v261001) | Historical release |

<details>
<summary><strong>Frequently asked questions</strong></summary>

**How is this different from a Codex subagent?**<br />
Subagents support delegation inside the main task. This skill runs a separate read-only CLI process with explicit scope, model, and output contracts for a second opinion before handoff. Use both when they cover different risks; avoid reviewing the same scope twice.

**Will it change my code?**<br />
The reviewer does not modify the reviewed repository. Any fixes by the main agent require your authorization.

**Does it need extra Python packages?**<br />
Ordinary reviews and the bundled schema do not. A custom `--schema` needs the optional `jsonschema` dependency. See the [installation instructions](references/usage-guide.md#自訂格式與驗證依賴).

**Will it update my CLI?**<br />
By default, a missing or outdated CLI stops the review. Use `--update-check` or `CODEX_REVIEWER_AUTO_UPDATE=1` to opt in. An explicit binary path, `--no-update-check`, or `--dry-run` prevents updates.

**Where can I check earlier validation results?**<br />
See the [validation history](references/usage-guide.md#相容性與保護措施) and the [v261001 release notes](references/releases/v261001.en.md) for their original scope.

</details>

---

<div align="center">

[Install Codex Reviewer](#install) · [Report an issue](https://github.com/BIGWOO/codex-reviewer/issues) · [繁體中文](README.zh-TW.md)

</div>
