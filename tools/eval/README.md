# OperitPlus Stax 2-Tier Localization Eval & Guardrails

Lightweight, stdlib-only (Python 3.12+ / `uv` friendly) localization quality harness inspired by the 2-tier Stax evaluation framework. Runs natively on Termux without heavy ML dependencies.

## Architecture

| Tier | Cost | Implementation | What It Catches |
| --- | --- | --- | --- |
| **Tier 1 (Deterministic)** | Zero ($0) | `heuristics.py` + `scripts/dev/check_i18n.py` | Printf (`%1$s`, `%2$d`, `%.1f`) & brace (`{var}`) placeholder drift, broken Android XML / ToolPkg Hjson escaping, dropped fenced code blocks / inline code / URLs / snake_case tool names / domain terms, leftover CJK & fullwidth punctuation, truncation or hallucinated essay bloat. |
| **Tier 2 (LLM-as-a-Judge)** | Low API cost | `rubrics.py` + `run_eval.py` | Natural fluency vs Chinglish (`TRANSLATION_FLUENCY`), semantic fidelity & negation/nuance drift (`TRANSLATION_GROUNDEDNESS`), Marketplace/ToolPkg scannability (`PLUGIN_METADATA_CLARITY`), and A-vs-B prompt benchmarking (`PAIRWISE_SXS` with optional `--swap-ab` position-bias debiasing). |

## Files

- `heuristics.py` — Tier-1 deterministic evaluator returning binary score (`1.0` / `0.0`), structured `HeuristicIssue` list, and diagnostic metrics.
- `rubrics.py` — Apache-2.0 Stax-inspired 6-part autorater templates (Metric Definition → Sub-Criteria → Discrete Anchors `0.0/0.25/0.5/0.75/1.0` → Step-by-Step Order → Strict 2-Line Parseable Output → 1-Shot Example) plus strict parser.
- `golden_dataset.jsonl` — 40 OperitPlus ZH→EN localization cases across Android UI strings, technical domains (`Shizuku`, `PRoot`, `ToolPkg`, `MCP`, `QuickJS`, `DataStore`, `AutoGLM`, `Compose DSL`), Market plugin metadata, and ToolPkg Hjson docs (including 14 synthetic bad candidates for negative regression checks).
- `run_eval.py` — CLI runner supporting `--offline`, `--mode pointwise|sxs`, `--compare-prompts`, and `--provider openai|deepseek|gemini|anthropic` with latency, token, and USD cost tracking plus JSON + Markdown reports.

## Quick Start

### 1. Fast repo guardrails & Kotlin CJK hotspot audit
```bash
# Existing check.sh + Tier-1 placeholder parity & leftover CJK checks
bash scripts/dev/check.sh --verbose

# Fail CI / local check if any Tier-1 warnings exist
python3 scripts/dev/check_i18n.py --strict

# Audit hardcoded CJK literals in app/src/main/java by category (ui / prompt / log_or_internal)
python3 scripts/dev/check_i18n.py --audit-kt | head -n 40
```

### 2. Zero-API offline self-test (CI / pre-commit friendly)
```bash
python3 tools/eval/run_eval.py --offline

# Also exercise offline prompt-comparison reporting
python3 tools/eval/run_eval.py --offline --compare-prompts --out-dir "${TMPDIR:-/tmp}/stax-report"
```

### 3. Live Tier-2 pointwise evaluation
Set the provider API key in your environment:
- `openai`: `OPENAI_API_KEY` (optional `OPENAI_BASE_URL`)
- `deepseek`: `DEEPSEEK_API_KEY`
- `gemini`: `GEMINI_API_KEY` or `GOOGLE_API_KEY`
- `anthropic`: `ANTHROPIC_API_KEY`

```bash
export GEMINI_API_KEY="..."
python3 tools/eval/run_eval.py --mode pointwise --provider gemini --limit 10
```

### 4. Side-by-side (`--compare-prompts`) prompt benchmark
Compares two translation prompts (`literal_baseline` vs `stax_operit_v1`, or custom prompt file paths) using Tier-1 heuristics + `PAIRWISE_SXS` judging (with `--swap-ab` debiasing):
```bash
export OPENAI_API_KEY="..."
python3 tools/eval/run_eval.py \
  --mode sxs \
  --compare-prompts \
  --provider openai \
  --prompt-a literal_baseline \
  --prompt-b stax_operit_v1 \
  --swap-ab \
  --limit 15
```

Reports (`.json` + `.md`) are written to `tools/eval/reports/` (or `--out-dir`) with per-item Tier-1 diagnostics, Tier-2 verdicts, latency (ms), token counts, and estimated USD cost.
