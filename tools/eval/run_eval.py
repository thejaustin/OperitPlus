#!/usr/bin/env python3
"""Stax 2-Tier Localization Eval Runner for OperitPlus (stdlib-only, Python 3.12+).

Tier 1 (Zero-cost, deterministic):
  - Placeholder parity (%1$s, %2$d, %.1f, {var})
  - Code block / inline code / URL / tool-name preservation
  - Android XML & ToolPkg Hjson escaping validity
  - Zero unintended CJK ideographs or fullwidth punctuation in English
  - Sensible ZH->EN length ratio

Tier 2 (LLM-as-a-Judge, 6-part Stax autorater rubrics):
  - Pointwise rubrics: TRANSLATION_FLUENCY, TRANSLATION_GROUNDEDNESS, PLUGIN_METADATA_CLARITY
  - Side-by-side rubric: PAIRWISE_SXS (with optional --swap-ab position-bias mitigation)
  - Prompt comparison mode (--compare-prompts): translates with Prompt A vs Prompt B
    and benchmarks Tier-1 pass rates + Tier-2 SxS win/tie/loss + latency/tokens/cost.

Examples:
  python3 tools/eval/run_eval.py --offline
  python3 tools/eval/run_eval.py --offline --compare-prompts --out-dir "${TMPDIR:-/tmp}/stax-report"
  python3 tools/eval/run_eval.py --mode pointwise --provider gemini --limit 10
  python3 tools/eval/run_eval.py --mode sxs --compare-prompts --provider openai --swap-ab
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# Allow running directly via `python3 tools/eval/run_eval.py` or as a module.
EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from heuristics import HeuristicResult, evaluate_translation  # noqa: E402
from rubrics import (  # noqa: E402
    PAIRWISE_SXS,
    PLUGIN_METADATA_CLARITY,
    RUBRICS,
    TRANSLATION_FLUENCY,
    TRANSLATION_GROUNDEDNESS,
    ParsedJudgement,
    invert_sxs_label,
    parse_rubric_response,
    render_pointwise_prompt,
    render_sxs_prompt,
)

DEFAULT_DATASET = EVAL_DIR / "golden_dataset.jsonl"

DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "deepseek": "deepseek-chat",
    "gemini": "gemini-2.5-flash",
    "anthropic": "claude-3-5-haiku-latest",
}

PROVIDER_ENV_KEYS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "anthropic": ("ANTHROPIC_API_KEY",),
}

# Approximate USD per 1M tokens (input, output) for cost tracking.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "claude-3-7-sonnet-latest": (3.00, 15.00),
    "claude-sonnet-4-20250514": (3.00, 15.00),
}

BUILTIN_TRANSLATION_PROMPTS: dict[str, str] = {
    "literal_baseline": (
        "Translate the following Chinese text for an Android app into English. "
        "Return ONLY the translated string with no commentary."
    ),
    "stax_operit_v1": (
        "You are localizing OperitPlus (an Android AI agent and ToolPkg runtime) from Chinese to "
        "natural, concise developer/Android English.\n"
        "Strict rules:\n"
        "1. Preserve ALL printf (%1$s, %2$d, %.1f) and brace ({var}) placeholders verbatim.\n"
        "2. Preserve ALL fenced code blocks, inline `code` spans, URLs, file paths, snake_case tool names, "
        "and product terms (Shizuku, PRoot, ToolPkg, MCP, QuickJS, DataStore, ADB, AutoGLM, Compose DSL).\n"
        "3. Respect target format escaping (for android_xml escape apostrophes as \\' and keep valid XML; "
        "for hjson avoid */ and broken escapes).\n"
        "4. Leave zero untranslated Chinese characters or fullwidth CJK punctuation unless an explicit "
        "language name is required.\n"
        "Return ONLY the English translation with no explanation or quotes."
    ),
}


@dataclass
class LLMCallResult:
    text: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    provider: str
    model: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.50, 2.00))
    return (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0


def _resolve_api_key(provider: str) -> str:
    for env_name in PROVIDER_ENV_KEYS[provider]:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    expected = " or ".join(PROVIDER_ENV_KEYS[provider])
    raise RuntimeError(f"Missing API key for provider '{provider}'. Set {expected}.")


def _http_post_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int = 60,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"HTTP {e.code} from {url}: {body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error calling {url}: {e.reason}") from e


def call_llm(
    *,
    provider: str,
    model: str,
    user_prompt: str,
    system_prompt: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 512,
    base_url: str | None = None,
    timeout: int = 60,
) -> LLMCallResult:
    """Invoke OpenAI, DeepSeek, Gemini, or Anthropic using stdlib urllib.request."""
    api_key = _resolve_api_key(provider)
    t0 = time.perf_counter()

    if provider in ("openai", "deepseek"):
        default_base = (
            os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
            if provider == "openai"
            else os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        )
        endpoint = f"{(base_url or default_base).rstrip('/')}/chat/completions"
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        resp = _http_post_json(endpoint, headers, payload, timeout=timeout)
        text = resp["choices"][0]["message"]["content"]
        usage = resp.get("usage", {})
        p_tok = int(usage.get("prompt_tokens", 0))
        c_tok = int(usage.get("completion_tokens", 0))

    elif provider == "gemini":
        root_url = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        endpoint = f"{root_url}/models/{model}:generateContent?key={api_key}"
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        headers = {"Content-Type": "application/json"}
        resp = _http_post_json(endpoint, headers, payload, timeout=timeout)
        parts = resp["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts)
        usage = resp.get("usageMetadata", {})
        p_tok = int(usage.get("promptTokenCount", 0))
        c_tok = int(usage.get("candidatesTokenCount", 0))

    elif provider == "anthropic":
        root_url = (base_url or "https://api.anthropic.com/v1").rstrip("/")
        endpoint = f"{root_url}/messages"
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if system_prompt:
            payload["system"] = system_prompt
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        resp = _http_post_json(endpoint, headers, payload, timeout=timeout)
        text = "".join(
            block.get("text", "")
            for block in resp.get("content", [])
            if block.get("type") == "text"
        )
        usage = resp.get("usage", {})
        p_tok = int(usage.get("input_tokens", 0))
        c_tok = int(usage.get("output_tokens", 0))

    else:
        raise ValueError(f"Unsupported provider: {provider}")

    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    cost = estimate_cost_usd(model, p_tok, c_tok)
    return LLMCallResult(
        text=text.strip(),
        latency_ms=latency_ms,
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        estimated_cost_usd=cost,
        provider=provider,
        model=model,
    )


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {e}") from e
    return rows


def load_candidate_map(path: Path | None) -> dict[str, str]:
    if not path:
        return {}
    mapping: dict[str, str] = {}
    for row in load_jsonl(path):
        item_id = row.get("id")
        cand = row.get("candidate_en") or row.get("translation") or row.get("text")
        if item_id and isinstance(cand, str):
            mapping[item_id] = cand
    return mapping


def resolve_prompt_text(spec: str) -> tuple[str, str]:
    """Resolve a prompt spec from built-in preset name, file path, or raw string."""
    if spec in BUILTIN_TRANSLATION_PROMPTS:
        return spec, BUILTIN_TRANSLATION_PROMPTS[spec]
    p = Path(spec)
    if p.exists() and p.is_file():
        return p.stem, p.read_text(encoding="utf-8").strip()
    return "custom_prompt", spec


def run_rubric_self_tests(sample_item: dict[str, Any]) -> dict[str, Any]:
    """Verify all 4 Stax 6-part rubrics render cleanly and strict parser behaves accurately."""
    rendered_ok = 0
    render_errors: list[str] = []

    required_sections = (
        "### 1. Single Metric Definition",
        "### 2. Explicit Sub-Criteria",
        "### 3. Discrete Anchored Rubric",
        "### 4. Mandatory Step-by-Step Evaluation Order",
        "### 5. Strict Parseable Output",
        "### 6. 1-Shot Example",
    )

    for name in (
        TRANSLATION_FLUENCY.name,
        TRANSLATION_GROUNDEDNESS.name,
        PLUGIN_METADATA_CLARITY.name,
    ):
        prompt = render_pointwise_prompt(
            name,
            source_zh=sample_item["source_zh"],
            candidate_en=sample_item["reference_en"],
            domain=sample_item.get("domain", "android_ui"),
            fmt=sample_item.get("format", "plain"),
            expected_terms=sample_item.get("expected_terms"),
        )
        missing = [sec for sec in required_sections if sec not in prompt]
        if missing:
            render_errors.append(f"{name}: missing sections {missing}")
        else:
            rendered_ok += 1

    sxs_prompt = render_sxs_prompt(
        source_zh=sample_item["source_zh"],
        candidate_a=sample_item["reference_en"],
        candidate_b=sample_item.get("bad_candidate_en") or sample_item["reference_en"],
        domain=sample_item.get("domain", "android_ui"),
        fmt=sample_item.get("format", "plain"),
        expected_terms=sample_item.get("expected_terms"),
    )
    missing_sxs = [sec for sec in required_sections if sec not in sxs_prompt]
    if missing_sxs:
        render_errors.append(f"{PAIRWISE_SXS.name}: missing sections {missing_sxs}")
    else:
        rendered_ok += 1

    parser_cases: list[tuple[str, str, bool, str | None, float | None]] = [
        (
            TRANSLATION_FLUENCY.name,
            "EXCELLENT\nRATIONALE: Natural Android technical English.",
            True,
            "EXCELLENT",
            1.0,
        ),
        (
            TRANSLATION_FLUENCY.name,
            "0.75\nRATIONALE: Clear phrasing with one tiny style blemish.",
            True,
            "GOOD",
            0.75,
        ),
        (
            TRANSLATION_GROUNDEDNESS.name,
            "```\nUNGROUNDED\nRATIONALE: Drops %2$d placeholder.\n```",
            True,
            "UNGROUNDED",
            0.0,
        ),
        (
            PLUGIN_METADATA_CLARITY.name,
            "CRISP (1.0)\nRATIONALE: Concise and actionable tool schema.",
            True,
            "CRISP",
            1.0,
        ),
        (
            PAIRWISE_SXS.name,
            "A_MUCH_BETTER\nRATIONALE: Candidate A keeps all placeholders intact.",
            True,
            "A_MUCH_BETTER",
            1.0,
        ),
        (
            PAIRWISE_SXS.name,
            "B_BETTER\nRATIONALE: Candidate B uses cleaner Android terminology.",
            True,
            "B_BETTER",
            -0.5,
        ),
        # Negative parser tests (must be rejected strictly)
        (
            TRANSLATION_FLUENCY.name,
            "SUPER_GREAT\nRATIONALE: Not a valid anchor label.",
            False,
            None,
            None,
        ),
        (
            TRANSLATION_GROUNDEDNESS.name,
            "FULLY_GROUNDED",
            False,
            None,
            None,
        ),
        (
            PAIRWISE_SXS.name,
            "A_WINS\nRATIONALE: Invalid verdict token.",
            False,
            None,
            None,
        ),
        (
            TRANSLATION_FLUENCY.name,
            "GOOD\nThis line forgets the required prefix.",
            False,
            "GOOD",
            0.75,
        ),
    ]

    parser_passed = 0
    parser_failures: list[str] = []
    for rubric_name, raw, exp_valid, exp_label, exp_score in parser_cases:
        parsed: ParsedJudgement = parse_rubric_response(rubric_name, raw)
        if (
            parsed.valid == exp_valid
            and parsed.label == exp_label
            and parsed.score == exp_score
        ):
            parser_passed += 1
        else:
            parser_failures.append(
                f"{rubric_name}: expected (valid={exp_valid}, label={exp_label}, score={exp_score}) "
                f"got (valid={parsed.valid}, label={parsed.label}, score={parsed.score}, err={parsed.error})"
            )

    # Verify swap inversion symmetry
    swap_ok = (
        invert_sxs_label("A_MUCH_BETTER") == "B_MUCH_BETTER"
        and invert_sxs_label("A_BETTER") == "B_BETTER"
        and invert_sxs_label("TIE") == "TIE"
        and invert_sxs_label("B_BETTER") == "A_BETTER"
        and invert_sxs_label("B_MUCH_BETTER") == "A_MUCH_BETTER"
    )
    if not swap_ok:
        parser_failures.append("invert_sxs_label failed symmetry check")

    return {
        "rubrics_rendered": rendered_ok,
        "rubrics_total": 4,
        "render_errors": render_errors,
        "parser_passed": parser_passed,
        "parser_total": len(parser_cases),
        "parser_failures": parser_failures,
        "ok": not render_errors and not parser_failures,
    }


def write_reports(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    mode = report.get("mode", "eval")
    json_path = out_dir / f"stax_{mode}_{ts}.json"
    md_path = out_dir / f"stax_{mode}_{ts}.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines: list[str] = [
        f"# OperitPlus Stax Localization Eval Report (`{mode}`)",
        "",
        f"- **Timestamp (UTC)**: `{report['timestamp_utc']}`",
        f"- **Dataset**: `{report['dataset']}` ({report['items_evaluated']} items)",
        f"- **Provider / Model**: `{report.get('provider', 'offline')}` / `{report.get('model', 'none')}`",
    ]
    summary = report.get("summary", {})
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("| --- | --- |")
    for key, val in summary.items():
        if isinstance(val, (dict, list)):
            lines.append(f"| `{key}` | `{json.dumps(val, ensure_ascii=False)}` |")
        else:
            lines.append(f"| `{key}` | `{val}` |")

    if report.get("failures"):
        lines.append("")
        lines.append("## Failures / Findings")
        lines.append("")
        for f in report["failures"][:40]:
            lines.append(f"- {f}")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def run_offline(
    dataset: list[dict[str, Any]],
    *,
    dataset_path: Path,
    compare_prompts: bool,
    candidates_a: dict[str, str],
    candidates_b: dict[str, str],
    out_dir: Path | None,
) -> int:
    ref_results: list[dict[str, Any]] = []
    ref_passed = 0
    ref_failures: list[str] = []

    neg_total = 0
    neg_caught = 0
    neg_failures: list[str] = []

    for item in dataset:
        item_id = item["id"]
        fmt = item.get("format", "plain")
        terms = item.get("expected_terms") or []
        allow_cjk = item.get("allow_cjk_terms") or []

        res: HeuristicResult = evaluate_translation(
            item["source_zh"],
            item["reference_en"],
            fmt=fmt,
            expected_terms=terms,
            allow_cjk_terms=allow_cjk,
        )
        if res.passed:
            ref_passed += 1
        else:
            ref_failures.append(
                f"REF FAIL {item_id}: {[i.check + ': ' + i.message for i in res.issues]}"
            )
        ref_results.append({"id": item_id, "domain": item.get("domain"), "result": res.to_dict()})

        if "bad_candidate_en" in item:
            neg_total += 1
            bad_res = evaluate_translation(
                item["source_zh"],
                item["bad_candidate_en"],
                fmt=fmt,
                expected_terms=terms,
                allow_cjk_terms=allow_cjk,
            )
            expected_checks = set(item.get("expected_bad_checks") or [])
            actual_checks = set(bad_res.error_checks())
            if not bad_res.passed and expected_checks.issubset(actual_checks):
                neg_caught += 1
            else:
                neg_failures.append(
                    f"NEG MISS {item_id}: expected={sorted(expected_checks)} actual={sorted(actual_checks)}"
                )

    rubric_check = run_rubric_self_tests(dataset[0])

    sxs_offline: dict[str, Any] | None = None
    if compare_prompts:
        a_pass, b_pass, compared = 0, 0, 0
        for item in dataset:
            item_id = item["id"]
            cand_a = candidates_a.get(item_id, item["reference_en"])
            cand_b = candidates_b.get(item_id, item.get("bad_candidate_en"))
            if cand_b is None:
                continue
            compared += 1
            ra = evaluate_translation(
                item["source_zh"],
                cand_a,
                fmt=item.get("format", "plain"),
                expected_terms=item.get("expected_terms"),
                allow_cjk_terms=item.get("allow_cjk_terms"),
            )
            rb = evaluate_translation(
                item["source_zh"],
                cand_b,
                fmt=item.get("format", "plain"),
                expected_terms=item.get("expected_terms"),
                allow_cjk_terms=item.get("allow_cjk_terms"),
            )
            a_pass += int(ra.passed)
            b_pass += int(rb.passed)
        sxs_offline = {
            "compared_items": compared,
            "tier1_pass_a": a_pass,
            "tier1_pass_b": b_pass,
        }

    all_ok = (ref_passed == len(dataset)) and (neg_caught == neg_total) and rubric_check["ok"]

    print("OperitPlus Stax Eval (offline self-test):")
    print(f"  Tier-1 golden references : {ref_passed}/{len(dataset)} passed ({100.0 * ref_passed / max(len(dataset), 1):.1f}%)")
    print(f"  Tier-1 synthetic bads    : {neg_caught}/{neg_total} caught with exact expected check(s)")
    print(
        f"  Tier-2 rubric templates  : {rubric_check['rubrics_rendered']}/{rubric_check['rubrics_total']} rendered "
        f"(6-part Stax schema verified)"
    )
    print(
        f"  Tier-2 strict parser     : {rubric_check['parser_passed']}/{rubric_check['parser_total']} self-tests passed"
    )
    if sxs_offline is not None:
        print(
            f"  Offline prompt compare   : A={sxs_offline['tier1_pass_a']}/{sxs_offline['compared_items']} "
            f"vs B={sxs_offline['tier1_pass_b']}/{sxs_offline['compared_items']} Tier-1 passes"
        )

    failures = ref_failures + neg_failures + rubric_check["render_errors"] + rubric_check["parser_failures"]
    for f in failures:
        print(f"  FAIL: {f}")

    if out_dir is not None:
        report = {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "mode": "offline_compare" if compare_prompts else "offline",
            "provider": "offline",
            "model": "deterministic",
            "dataset": str(dataset_path),
            "items_evaluated": len(dataset),
            "summary": {
                "tier1_ref_pass_rate": f"{ref_passed}/{len(dataset)}",
                "tier1_negative_catch_rate": f"{neg_caught}/{neg_total}",
                "rubric_templates_verified": f"{rubric_check['rubrics_rendered']}/{rubric_check['rubrics_total']}",
                "parser_self_tests": f"{rubric_check['parser_passed']}/{rubric_check['parser_total']}",
                "status": "PASS" if all_ok else "FAIL",
                **({"offline_compare": sxs_offline} if sxs_offline else {}),
            },
            "failures": failures,
            "reference_results": ref_results,
        }
        jp, mp = write_reports(report, out_dir)
        print(f"  Reports written: {jp}, {mp}")

    print(f"Result: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


def run_live_pointwise(
    dataset: list[dict[str, Any]],
    *,
    dataset_path: Path,
    provider: str,
    model: str,
    base_url: str | None,
    rubric_names: list[str],
    candidates: dict[str, str],
    temperature: float,
    out_dir: Path,
) -> int:
    total_latency_ms = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0

    tier1_passes = 0
    rubric_scores: dict[str, list[float]] = {r: [] for r in rubric_names}
    parse_failures = 0
    records: list[dict[str, Any]] = []
    failures: list[str] = []

    for item in dataset:
        item_id = item["id"]
        cand = candidates.get(item_id, item["reference_en"])
        t1 = evaluate_translation(
            item["source_zh"],
            cand,
            fmt=item.get("format", "plain"),
            expected_terms=item.get("expected_terms"),
            allow_cjk_terms=item.get("allow_cjk_terms"),
        )
        tier1_passes += int(t1.passed)
        if not t1.passed:
            failures.append(f"Tier-1 {item_id}: {t1.error_checks()}")

        judgements: dict[str, Any] = {}
        for rname in rubric_names:
            prompt = render_pointwise_prompt(
                rname,
                source_zh=item["source_zh"],
                candidate_en=cand,
                domain=item.get("domain", "android_ui"),
                fmt=item.get("format", "plain"),
                expected_terms=item.get("expected_terms"),
            )
            call = call_llm(
                provider=provider,
                model=model,
                user_prompt=prompt,
                temperature=temperature,
                max_tokens=200,
                base_url=base_url,
            )
            total_latency_ms += call.latency_ms
            total_prompt_tokens += call.prompt_tokens
            total_completion_tokens += call.completion_tokens
            total_cost_usd += call.estimated_cost_usd

            parsed = parse_rubric_response(rname, call.text)
            if parsed.valid and parsed.score is not None:
                rubric_scores[rname].append(parsed.score)
            else:
                parse_failures += 1
                failures.append(f"Parse fail {item_id} [{rname}]: {parsed.error}")
            judgements[rname] = {
                "parsed": parsed.to_dict(),
                "latency_ms": call.latency_ms,
                "prompt_tokens": call.prompt_tokens,
                "completion_tokens": call.completion_tokens,
                "estimated_cost_usd": round(call.estimated_cost_usd, 6),
            }

        records.append(
            {
                "id": item_id,
                "domain": item.get("domain"),
                "candidate_en": cand,
                "tier1": t1.to_dict(),
                "tier2": judgements,
            }
        )

    avg_scores = {
        r: round(sum(vals) / len(vals), 4) if vals else None
        for r, vals in rubric_scores.items()
    }
    report = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": "pointwise",
        "provider": provider,
        "model": model,
        "dataset": str(dataset_path),
        "items_evaluated": len(dataset),
        "summary": {
            "tier1_pass_rate": f"{tier1_passes}/{len(dataset)}",
            "avg_rubric_scores": avg_scores,
            "parse_failures": parse_failures,
            "total_latency_ms": round(total_latency_ms, 2),
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
            "estimated_cost_usd": round(total_cost_usd, 6),
        },
        "failures": failures,
        "records": records,
    }
    jp, mp = write_reports(report, out_dir)
    print(f"Pointwise eval complete ({provider}/{model}, {len(dataset)} items):")
    print(f"  Tier-1 pass rate : {tier1_passes}/{len(dataset)}")
    print(f"  Avg Tier-2 scores: {avg_scores}")
    print(
        f"  Usage            : {total_prompt_tokens} prompt + {total_completion_tokens} completion tokens, "
        f"{total_latency_ms:.0f}ms total, ~${total_cost_usd:.5f}"
    )
    print(f"  Reports          : {jp}, {mp}")
    return 0


def run_live_sxs(
    dataset: list[dict[str, Any]],
    *,
    dataset_path: Path,
    provider: str,
    model: str,
    base_url: str | None,
    compare_prompts: bool,
    prompt_a_spec: str,
    prompt_b_spec: str,
    candidates_a: dict[str, str],
    candidates_b: dict[str, str],
    swap_ab: bool,
    temperature: float,
    out_dir: Path,
) -> int:
    name_a, sys_a = resolve_prompt_text(prompt_a_spec)
    name_b, sys_b = resolve_prompt_text(prompt_b_spec)

    total_latency_ms = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost_usd = 0.0

    t1_a_pass = 0
    t1_b_pass = 0
    verdict_counts: dict[str, int] = {
        "A_MUCH_BETTER": 0,
        "A_BETTER": 0,
        "TIE": 0,
        "B_BETTER": 0,
        "B_MUCH_BETTER": 0,
        "INVALID": 0,
        "DISAGREE_ON_SWAP": 0,
    }
    records: list[dict[str, Any]] = []
    failures: list[str] = []

    for item in dataset:
        item_id = item["id"]
        fmt = item.get("format", "plain")
        terms = item.get("expected_terms") or []
        allow_cjk = item.get("allow_cjk_terms") or []

        # Obtain Candidate A and Candidate B (either pre-supplied or generated via --compare-prompts)
        cand_a = candidates_a.get(item_id)
        cand_b = candidates_b.get(item_id)

        if compare_prompts:
            user_msg = (
                f"Format: {fmt}\n"
                f"Domain: {item.get('domain', 'android_ui')}\n"
                f"Chinese source:\n{item['source_zh']}"
            )
            if cand_a is None:
                gen_a = call_llm(
                    provider=provider,
                    model=model,
                    system_prompt=sys_a,
                    user_prompt=user_msg,
                    temperature=temperature,
                    max_tokens=512,
                    base_url=base_url,
                )
                cand_a = gen_a.text
                total_latency_ms += gen_a.latency_ms
                total_prompt_tokens += gen_a.prompt_tokens
                total_completion_tokens += gen_a.completion_tokens
                total_cost_usd += gen_a.estimated_cost_usd
            if cand_b is None:
                gen_b = call_llm(
                    provider=provider,
                    model=model,
                    system_prompt=sys_b,
                    user_prompt=user_msg,
                    temperature=temperature,
                    max_tokens=512,
                    base_url=base_url,
                )
                cand_b = gen_b.text
                total_latency_ms += gen_b.latency_ms
                total_prompt_tokens += gen_b.prompt_tokens
                total_completion_tokens += gen_b.completion_tokens
                total_cost_usd += gen_b.estimated_cost_usd
        else:
            cand_a = cand_a if cand_a is not None else item["reference_en"]
            cand_b = cand_b if cand_b is not None else item.get("bad_candidate_en")
            if cand_b is None:
                continue

        res_a = evaluate_translation(
            item["source_zh"], cand_a, fmt=fmt, expected_terms=terms, allow_cjk_terms=allow_cjk
        )
        res_b = evaluate_translation(
            item["source_zh"], cand_b, fmt=fmt, expected_terms=terms, allow_cjk_terms=allow_cjk
        )
        t1_a_pass += int(res_a.passed)
        t1_b_pass += int(res_b.passed)

        sxs_prompt = render_sxs_prompt(
            source_zh=item["source_zh"],
            candidate_a=cand_a,
            candidate_b=cand_b,
            domain=item.get("domain", "android_ui"),
            fmt=fmt,
            expected_terms=terms,
        )
        judge1 = call_llm(
            provider=provider,
            model=model,
            user_prompt=sxs_prompt,
            temperature=0.0,
            max_tokens=200,
            base_url=base_url,
        )
        total_latency_ms += judge1.latency_ms
        total_prompt_tokens += judge1.prompt_tokens
        total_completion_tokens += judge1.completion_tokens
        total_cost_usd += judge1.estimated_cost_usd
        p1 = parse_rubric_response(PAIRWISE_SXS.name, judge1.text)

        final_verdict = p1.label if p1.valid and p1.label else "INVALID"
        p2_dict: dict[str, Any] | None = None

        if swap_ab and p1.valid and p1.label:
            swapped_prompt = render_sxs_prompt(
                source_zh=item["source_zh"],
                candidate_a=cand_b,
                candidate_b=cand_a,
                domain=item.get("domain", "android_ui"),
                fmt=fmt,
                expected_terms=terms,
            )
            judge2 = call_llm(
                provider=provider,
                model=model,
                user_prompt=swapped_prompt,
                temperature=0.0,
                max_tokens=200,
                base_url=base_url,
            )
            total_latency_ms += judge2.latency_ms
            total_prompt_tokens += judge2.prompt_tokens
            total_completion_tokens += judge2.completion_tokens
            total_cost_usd += judge2.estimated_cost_usd
            p2 = parse_rubric_response(PAIRWISE_SXS.name, judge2.text)
            p2_dict = p2.to_dict()
            if p2.valid and p2.label:
                aligned = invert_sxs_label(p2.label)
                if aligned != p1.label:
                    final_verdict = "DISAGREE_ON_SWAP"
            else:
                final_verdict = "INVALID"

        verdict_counts[final_verdict] = verdict_counts.get(final_verdict, 0) + 1
        if final_verdict == "INVALID":
            failures.append(f"SxS parse fail {item_id}: {p1.error}")

        records.append(
            {
                "id": item_id,
                "candidate_a": cand_a,
                "candidate_b": cand_b,
                "tier1_a": res_a.to_dict(),
                "tier1_b": res_b.to_dict(),
                "verdict": final_verdict,
                "judge_forward": p1.to_dict(),
                **({"judge_swapped": p2_dict} if p2_dict else {}),
            }
        )

    evaluated = len(records)
    report = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": "sxs_compare_prompts" if compare_prompts else "sxs",
        "provider": provider,
        "model": model,
        "dataset": str(dataset_path),
        "items_evaluated": evaluated,
        "summary": {
            "prompt_a": name_a if compare_prompts else "candidates_a_or_ref",
            "prompt_b": name_b if compare_prompts else "candidates_b_or_bad",
            "tier1_pass_a": f"{t1_a_pass}/{evaluated}",
            "tier1_pass_b": f"{t1_b_pass}/{evaluated}",
            "sxs_verdicts": verdict_counts,
            "swap_debiasing": swap_ab,
            "total_latency_ms": round(total_latency_ms, 2),
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
            "estimated_cost_usd": round(total_cost_usd, 6),
        },
        "failures": failures,
        "records": records,
    }
    jp, mp = write_reports(report, out_dir)
    print(f"SxS eval complete ({provider}/{model}, {evaluated} items):")
    print(f"  Tier-1 pass A vs B: {t1_a_pass}/{evaluated} vs {t1_b_pass}/{evaluated}")
    print(f"  SxS verdicts      : {verdict_counts}")
    print(
        f"  Usage             : {total_prompt_tokens} prompt + {total_completion_tokens} completion tokens, "
        f"{total_latency_ms:.0f}ms total, ~${total_cost_usd:.5f}"
    )
    print(f"  Reports           : {jp}, {mp}")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Stax 2-Tier Localization Eval Runner for OperitPlus.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run zero-API Tier-1 heuristics, rubric rendering, and parser self-tests.",
    )
    parser.add_argument(
        "--mode",
        choices=("pointwise", "sxs"),
        default="pointwise",
        help="Evaluation mode for live runs (default: pointwise).",
    )
    parser.add_argument(
        "--provider",
        choices=("openai", "deepseek", "gemini", "anthropic"),
        default="gemini",
        help="LLM provider for live runs (reads API key from env).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model override (defaults to provider's lightweight judge model).",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Optional OpenAI-compatible or custom provider base URL.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
        help=f"Path to golden JSONL dataset (default: {DEFAULT_DATASET}).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max number of dataset items to evaluate.",
    )
    parser.add_argument(
        "--rubrics",
        default=f"{TRANSLATION_FLUENCY.name},{TRANSLATION_GROUNDEDNESS.name},{PLUGIN_METADATA_CLARITY.name}",
        help="Comma-separated pointwise rubrics to evaluate.",
    )
    parser.add_argument(
        "--candidates",
        type=Path,
        default=None,
        help="Optional JSONL file with {id, candidate_en} for pointwise mode.",
    )
    parser.add_argument(
        "--compare-prompts",
        action="store_true",
        help="Benchmark two candidate translation prompts side-by-side (switches mode to sxs in live runs).",
    )
    parser.add_argument(
        "--prompt-a",
        default="literal_baseline",
        help="Prompt A preset name, file path, or raw string (default: literal_baseline).",
    )
    parser.add_argument(
        "--prompt-b",
        default="stax_operit_v1",
        help="Prompt B preset name, file path, or raw string (default: stax_operit_v1).",
    )
    parser.add_argument(
        "--candidates-a",
        type=Path,
        default=None,
        help="Optional pre-generated Candidate A JSONL ({id, candidate_en}) for SxS.",
    )
    parser.add_argument(
        "--candidates-b",
        type=Path,
        default=None,
        help="Optional pre-generated Candidate B JSONL ({id, candidate_en}) for SxS.",
    )
    parser.add_argument(
        "--swap-ab",
        action="store_true",
        help="Run each SxS judgement twice (A vs B and B vs A) to detect position bias.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.0,
        help="Sampling temperature for live calls (default: 0.0).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Directory for JSON + Markdown reports (default: tools/eval/reports for live runs).",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    dataset = load_jsonl(args.dataset)
    if args.limit is not None:
        dataset = dataset[: args.limit]
    if not dataset:
        sys.exit(f"Dataset is empty: {args.dataset}")

    cand_a = load_candidate_map(args.candidates_a)
    cand_b = load_candidate_map(args.candidates_b)

    if args.offline:
        return run_offline(
            dataset,
            dataset_path=args.dataset,
            compare_prompts=args.compare_prompts,
            candidates_a=cand_a,
            candidates_b=cand_b,
            out_dir=args.out_dir,
        )

    model = args.model or DEFAULT_MODELS[args.provider]
    out_dir = args.out_dir or (EVAL_DIR / "reports")

    if args.mode == "sxs" or args.compare_prompts:
        return run_live_sxs(
            dataset,
            dataset_path=args.dataset,
            provider=args.provider,
            model=model,
            base_url=args.base_url,
            compare_prompts=args.compare_prompts,
            prompt_a_spec=args.prompt_a,
            prompt_b_spec=args.prompt_b,
            candidates_a=cand_a,
            candidates_b=cand_b,
            swap_ab=args.swap_ab,
            temperature=args.temperature,
            out_dir=out_dir,
        )

    rubric_names = [r.strip() for r in args.rubrics.split(",") if r.strip()]
    for r in rubric_names:
        if r not in RUBRICS or RUBRICS[r].mode != "pointwise":
            sys.exit(f"Invalid pointwise rubric: {r!r}")

    return run_live_pointwise(
        dataset,
        dataset_path=args.dataset,
        provider=args.provider,
        model=model,
        base_url=args.base_url,
        rubric_names=rubric_names,
        candidates=load_candidate_map(args.candidates),
        temperature=args.temperature,
        out_dir=out_dir,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
