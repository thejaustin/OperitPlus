#!/usr/bin/env python3
"""Apache-2.0 Stax-inspired 6-part LLM-as-a-Judge autorater rubrics & strict parser.

Every rubric prompt follows the 6-part Stax autorater structure:
  1. Single Metric Definition
  2. Explicit Sub-Criteria
  3. Discrete Anchored Rubric (0.0 / 0.25 / 0.5 / 0.75 / 1.0 or SxS verdicts)
  4. Mandatory Step-by-Step Evaluation Order
  5. Strict Parseable Output (Line 1: anchor label, Line 2: RATIONALE: ...)
  6. 1-Shot Worked Example grounded in OperitPlus ZH->EN localization
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

POINTWISE_ANCHORS: tuple[float, ...] = (0.0, 0.25, 0.5, 0.75, 1.0)


@dataclass(frozen=True)
class RubricSpec:
    name: str
    mode: str  # "pointwise" | "sxs"
    label_to_score: dict[str, float]
    template: str


@dataclass
class ParsedJudgement:
    valid: bool
    rubric: str
    label: str | None
    score: float | None
    rationale: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


TRANSLATION_FLUENCY = RubricSpec(
    name="TRANSLATION_FLUENCY",
    mode="pointwise",
    label_to_score={
        "POOR": 0.0,
        "FAIR": 0.25,
        "ACCEPTABLE": 0.5,
        "GOOD": 0.75,
        "EXCELLENT": 1.0,
    },
    template="""\
### 1. Single Metric Definition
Evaluate **Translation Fluency**: how natural, idiomatic, and native-grade the English translation reads for an Android developer/power-user product (OperitPlus), independent of factual fidelity.

### 2. Explicit Sub-Criteria
- **Idiomatic Technical English**: Uses standard Android/CLI/AI phrasing (e.g., "Tap", "Permissions", "Context window", "Sub-agent") rather than literal Chinese calques ("click the button of...", "open the switch of...").
- **Grammar & Syntax**: Correct articles, prepositions, tense, agreement, and punctuation with zero awkward machine-translation cadence.
- **UI & Register Fit**: Concise and action-oriented for UI strings/buttons/toasts; crisp and clear for settings descriptions and docs.
- **Readability**: Flows effortlessly without wordy filler, redundant clauses, or Chinglish phrasing.

### 3. Discrete Anchored Rubric
- `POOR` (0.0): Broken grammar, unreadable machine translation, or heavy untranslated fragments.
- `FAIR` (0.25): Understandable only with effort; glaring Chinglish calques, wrong register, or multiple grammatical errors.
- `ACCEPTABLE` (0.5): Grammatically passable and understandable, but noticeably stiff, overly literal, or wordy compared to native technical English.
- `GOOD` (0.75): Natural, clear technical English with at most one minor stylistic or phrasing blemish.
- `EXCELLENT` (1.0): Indistinguishable from native English technical writing; crisp, idiomatic, and perfectly matched to UI/product register.

### 4. Mandatory Step-by-Step Evaluation Order
Follow these steps internally before writing your final 2-line output:
1. Read the source Chinese (`source_zh`) and context (`domain`, `format`) to understand the intended UI/product register.
2. Read the candidate English (`candidate_en`) aloud mentally as an English-speaking Android power user.
3. Check for grammatical errors, unnatural calques, redundant wording, or register mismatches.
4. Select the single discrete anchor (`POOR`, `FAIR`, `ACCEPTABLE`, `GOOD`, or `EXCELLENT`) that best fits.
5. Output ONLY the exact 2-line format below.

### 5. Strict Parseable Output
Return EXACTLY 2 lines and nothing else (no markdown fences, no extra commentary):
Line 1: One label from `POOR | FAIR | ACCEPTABLE | GOOD | EXCELLENT`
Line 2: `RATIONALE: <one concise sentence citing the specific phrasing strength or flaw>`

### 6. 1-Shot Example
Input:
- domain: `android_ui`
- format: `android_xml`
- source_zh: `MCP服务器启动失败，您可以点击右上角的\\"跳过\\"继续`
- candidate_en: `MCP server start failed, you can click the top-right corner's \\"Skip\\" to continue doing`

Output:
FAIR
RATIONALE: Contains awkward literal calques ("start failed", "top-right corner's", "to continue doing") instead of idiomatic Android UI English ("MCP server failed to start. Tap \\"Skip\\" in the top right to continue.").

---
### Evaluation Input
- domain: `{domain}`
- format: `{format}`
- source_zh: `{source_zh}`
- candidate_en: `{candidate_en}`
""",
)


TRANSLATION_GROUNDEDNESS = RubricSpec(
    name="TRANSLATION_GROUNDEDNESS",
    mode="pointwise",
    label_to_score={
        "UNGROUNDED": 0.0,
        "MAJOR_DRIFT": 0.25,
        "PARTIAL": 0.5,
        "MOSTLY_GROUNDED": 0.75,
        "FULLY_GROUNDED": 1.0,
    },
    template="""\
### 1. Single Metric Definition
Evaluate **Translation Groundedness**: how faithfully and completely the English candidate preserves the exact meaning, constraints, technical terms, placeholders, code identifiers, and URLs of the Chinese source, with zero hallucination or omission.

### 2. Explicit Sub-Criteria
- **Semantic Faithfulness**: Every condition, negation, warning, default value, and causal claim matches `source_zh` exactly.
- **Zero Hallucination / Omission**: Adds no invented instructions, disclaimers, or features, and drops no meaningful detail.
- **Technical Term & Identifier Integrity**: Exact preservation of product/tech terms (`Shizuku`, `PRoot`, `ToolPkg`, `MCP`, `QuickJS`, `DataStore`, `ADB`, `AutoGLM`), file paths, URLs, code blocks, and tool/parameter names.
- **Placeholder & Escape Parity**: Every printf specifier (`%1$s`, `%2$d`, `%.1f`) and brace placeholder (`{var}`) maps to the exact same semantic slot without reordering mistakes or corruption.

### 3. Discrete Anchored Rubric
- `UNGROUNDED` (0.0): Wrong meaning, inverted logic/negation, broken/dropped placeholders, hallucinated claims, or heavily truncated.
- `MAJOR_DRIFT` (0.25): Significant omission, mistranslated technical concept, or corrupted/altered tool or API identifier.
- `PARTIAL` (0.5): Core intent is mostly intact, but misses a secondary qualifier, softens a warning, or introduces slight inaccuracy.
- `MOSTLY_GROUNDED` (0.75): Accurate meaning and all technical terms/placeholders preserved, with only a tiny nuance shift.
- `FULLY_GROUNDED` (1.0): 100% semantically faithful; every nuance, technical term, identifier, placeholder, and URL is preserved with zero drift.

### 4. Mandatory Step-by-Step Evaluation Order
Follow these steps internally before writing your final 2-line output:
1. Inventory all factual clauses, negations, numeric limits, placeholders, code spans, URLs, and technical terms in `source_zh`.
2. Verify each inventoried item against `candidate_en` for presence and semantic accuracy.
3. Check `candidate_en` for any added claims not grounded in `source_zh`.
4. Assign the single discrete anchor (`UNGROUNDED`, `MAJOR_DRIFT`, `PARTIAL`, `MOSTLY_GROUNDED`, or `FULLY_GROUNDED`).
5. Output ONLY the exact 2-line format below.

### 5. Strict Parseable Output
Return EXACTLY 2 lines and nothing else (no markdown fences, no extra commentary):
Line 1: One label from `UNGROUNDED | MAJOR_DRIFT | PARTIAL | MOSTLY_GROUNDED | FULLY_GROUNDED`
Line 2: `RATIONALE: <one concise sentence naming any drift, omission, hallucination, or confirming full fidelity>`

### 6. 1-Shot Example
Input:
- domain: `technical_ui`
- format: `android_xml`
- expected_terms: `QuickJS, JVM, PSS`
- source_zh: `内存数据来自插件使用的 QuickJS 实例，不包含宿主 App 的 JVM、Native 和 PSS。`
- candidate_en: `Memory usage comes from the plugin's QuickJS runtime, including host JVM and PSS.`

Output:
UNGROUNDED
RATIONALE: Inverts the negation ("不包含" = excludes -> mistranslated as "including") and drops Native heap.

---
### Evaluation Input
- domain: `{domain}`
- format: `{format}`
- expected_terms: `{expected_terms}`
- source_zh: `{source_zh}`
- candidate_en: `{candidate_en}`
""",
)


PLUGIN_METADATA_CLARITY = RubricSpec(
    name="PLUGIN_METADATA_CLARITY",
    mode="pointwise",
    label_to_score={
        "UNCLEAR": 0.0,
        "VAGUE": 0.25,
        "ADEQUATE": 0.5,
        "CLEAR": 0.75,
        "CRISP": 1.0,
    },
    template="""\
### 1. Single Metric Definition
Evaluate **Plugin Metadata Clarity**: how concise, scannable, and immediately actionable an English Market plugin title/description or ToolPkg tool/parameter description is for both end users browsing the Marketplace and LLMs selecting/calling the tool.

### 2. Explicit Sub-Criteria
- **Actionability & Scope**: Immediately communicates what the plugin/tool does, when to use it, and what inputs/outputs it expects.
- **Scannability**: Concise phrasing without bloated filler ("This tool is used for providing the functionality of...").
- **Parameter & Format Precision**: Clearly communicates expected formats, defaults, separators, or constraints (e.g., `'yyyy-MM-dd'`, `|` delimiter, `default: false`) when present in source.
- **Consistency**: Uses clean title case for display names and imperative/direct style for tool descriptions.

### 3. Discrete Anchored Rubric
- `UNCLEAR` (0.0): Confusing, misleading, or omits the core capability or required input format.
- `VAGUE` (0.25): Overly generic, wordy, or ambiguous about what the plugin/tool does or expects.
- `ADEQUATE` (0.5): Communicates basic function, but verbose, awkward, or slightly unclear on constraints/format.
- `CLEAR` (0.75): Direct, accurate, and easy to scan for both users and LLMs, with minor polish possible.
- `CRISP` (1.0): Exceptionally concise, unambiguous, and immediately actionable for Marketplace browsing and LLM tool calling.

### 4. Mandatory Step-by-Step Evaluation Order
Follow these steps internally before writing your final 2-line output:
1. Identify whether the item is a plugin title, Market description, tool description, or parameter description.
2. Check if the core capability and all format/default constraints from `source_zh` are immediately clear in `candidate_en`.
3. Check for fluff, ambiguity, or weak verbs that hurt scannability or LLM tool selection.
4. Select the single discrete anchor (`UNCLEAR`, `VAGUE`, `ADEQUATE`, `CLEAR`, or `CRISP`).
5. Output ONLY the exact 2-line format below.

### 5. Strict Parseable Output
Return EXACTLY 2 lines and nothing else (no markdown fences, no extra commentary):
Line 1: One label from `UNCLEAR | VAGUE | ADEQUATE | CLEAR | CRISP`
Line 2: `RATIONALE: <one concise sentence evaluating scannability, precision, and actionability>`

### 6. 1-Shot Example
Input:
- domain: `toolpkg_hjson`
- format: `hjson`
- source_zh: `通过 DOI (Digital Object Identifier) 查询文章的详细信息`
- candidate_en: `Query article details by DOI (Digital Object Identifier).`

Output:
CRISP
RATIONALE: Concise imperative phrasing that clearly states both the action and the exact lookup key (DOI).

---
### Evaluation Input
- domain: `{domain}`
- format: `{format}`
- source_zh: `{source_zh}`
- candidate_en: `{candidate_en}`
""",
)


PAIRWISE_SXS = RubricSpec(
    name="PAIRWISE_SXS",
    mode="sxs",
    label_to_score={
        "A_MUCH_BETTER": 1.0,
        "A_BETTER": 0.5,
        "TIE": 0.0,
        "B_BETTER": -0.5,
        "B_MUCH_BETTER": -1.0,
    },
    template="""\
### 1. Single Metric Definition
Evaluate **Side-by-Side Localization Quality (A vs B)**: determine which English localization (`Candidate A` or `Candidate B`) is better overall for OperitPlus, prioritizing factual/technical groundedness first, then natural fluency and UI/metadata clarity.

### 2. Explicit Sub-Criteria (in Priority Order)
1. **Hard Correctness (Highest Weight)**: Exact placeholder parity (`%1$s`, `{var}`), intact code/URLs/tool names/technical terms, zero leftover CJK, and faithful meaning with zero hallucination or omission.
2. **Fluency & Native Register**: Idiomatic Android/developer English vs stiff literal translation.
3. **Clarity & Conciseness**: Scannable, direct wording well-suited for UI, Marketplace cards, or LLM tool schemas.

### 3. Discrete Anchored Rubric
- `A_MUCH_BETTER`: Candidate A is clearly superior (e.g., B has a correctness/placeholder/term bug, severe omission, or heavy Chinglish while A is accurate and fluent).
- `A_BETTER`: Both are acceptable, but Candidate A is noticeably more idiomatic, concise, or accurate on a subtle detail.
- `TIE`: Both are effectively equivalent in fidelity, fluency, and clarity (minor stylistic preferences only).
- `B_BETTER`: Both are acceptable, but Candidate B is noticeably more idiomatic, concise, or accurate on a subtle detail.
- `B_MUCH_BETTER`: Candidate B is clearly superior (e.g., A has a correctness/placeholder/term bug, severe omission, or heavy Chinglish while B is accurate and fluent).

### 4. Mandatory Step-by-Step Evaluation Order
Follow these steps internally before writing your final 2-line output:
1. Check both candidates against `source_zh` for hard errors (meaning drift, dropped/altered placeholders, mangled terms/URLs/code, leftover CJK).
2. If one candidate has a hard error and the other does not, award `*_MUCH_BETTER` to the error-free candidate.
3. Otherwise compare fluency, native technical register, and conciseness without favoring length or position (A vs B).
4. Choose the single verdict label (`A_MUCH_BETTER`, `A_BETTER`, `TIE`, `B_BETTER`, or `B_MUCH_BETTER`).
5. Output ONLY the exact 2-line format below.

### 5. Strict Parseable Output
Return EXACTLY 2 lines and nothing else (no markdown fences, no extra commentary):
Line 1: One label from `A_MUCH_BETTER | A_BETTER | TIE | B_BETTER | B_MUCH_BETTER`
Line 2: `RATIONALE: <one concise sentence naming the decisive difference between A and B>`

### 6. 1-Shot Example
Input:
- domain: `android_ui`
- format: `android_xml`
- source_zh: `正在启动插件 (%1$d/%2$d)%3$s...`
- candidate_a: `Starting plugin (%1$d/%2$d)%3$s...`
- candidate_b: `Plugin is now starting up (%1$d/%2$d)...`

Output:
A_MUCH_BETTER
RATIONALE: Candidate A preserves all three placeholders including %3$s and uses concise Android status phrasing, while Candidate B drops %3$s and is wordier.

---
### Evaluation Input
- domain: `{domain}`
- format: `{format}`
- expected_terms: `{expected_terms}`
- source_zh: `{source_zh}`
- candidate_a: `{candidate_a}`
- candidate_b: `{candidate_b}`
""",
)


RUBRICS: dict[str, RubricSpec] = {
    TRANSLATION_FLUENCY.name: TRANSLATION_FLUENCY,
    TRANSLATION_GROUNDEDNESS.name: TRANSLATION_GROUNDEDNESS,
    PLUGIN_METADATA_CLARITY.name: PLUGIN_METADATA_CLARITY,
    PAIRWISE_SXS.name: PAIRWISE_SXS,
}


_TEMPLATE_TOKEN_RE = re.compile(
    r"\{(domain|format|expected_terms|source_zh|candidate_en|candidate_a|candidate_b)\}"
)


def _render_template(template: str, values: dict[str, str]) -> str:
    return _TEMPLATE_TOKEN_RE.sub(lambda m: values[m.group(1)], template)


def render_pointwise_prompt(
    rubric_name: str,
    *,
    source_zh: str,
    candidate_en: str,
    domain: str = "android_ui",
    fmt: str = "plain",
    expected_terms: list[str] | None = None,
) -> str:
    """Render a 6-part Stax pointwise autorater prompt."""
    spec = RUBRICS[rubric_name]
    if spec.mode != "pointwise":
        raise ValueError(f"Rubric {rubric_name!r} is not a pointwise rubric")
    terms_str = ", ".join(expected_terms) if expected_terms else "(none specified)"
    return _render_template(
        spec.template,
        {
            "domain": domain,
            "format": fmt,
            "expected_terms": terms_str,
            "source_zh": source_zh,
            "candidate_en": candidate_en,
        },
    )


def render_sxs_prompt(
    *,
    source_zh: str,
    candidate_a: str,
    candidate_b: str,
    domain: str = "android_ui",
    fmt: str = "plain",
    expected_terms: list[str] | None = None,
) -> str:
    """Render the 6-part Stax pairwise SxS autorater prompt."""
    terms_str = ", ".join(expected_terms) if expected_terms else "(none specified)"
    return _render_template(
        PAIRWISE_SXS.template,
        {
            "domain": domain,
            "format": fmt,
            "expected_terms": terms_str,
            "source_zh": source_zh,
            "candidate_a": candidate_a,
            "candidate_b": candidate_b,
        },
    )


_CODE_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```\s*$", re.DOTALL)
_RATIONALE_PREFIX_RE = re.compile(r"^RATIONALE\s*:\s*(.+)$", re.IGNORECASE)


def _clean_response_lines(raw_text: str) -> list[str]:
    text = raw_text.strip()
    fence = _CODE_FENCE_RE.match(text)
    if fence:
        text = fence.group(1).strip()
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_rubric_response(rubric_name: str, raw_text: str) -> ParsedJudgement:
    """Strictly parse Line 1 (anchor label) and Line 2 (RATIONALE: ...) from autorater output."""
    if rubric_name not in RUBRICS:
        return ParsedJudgement(
            valid=False,
            rubric=rubric_name,
            label=None,
            score=None,
            rationale="",
            error=f"Unknown rubric: {rubric_name}",
        )
    spec = RUBRICS[rubric_name]
    lines = _clean_response_lines(raw_text)
    if len(lines) < 2:
        return ParsedJudgement(
            valid=False,
            rubric=rubric_name,
            label=None,
            score=None,
            rationale="",
            error=f"Expected 2 non-empty lines (label + RATIONALE), got {len(lines)}",
        )

    line1 = lines[0].strip().strip("`*").upper()
    # Allow optional trailing numeric anchor like "GOOD (0.75)" only if prefix is exact label.
    token = line1.split()[0] if line1 else ""
    label: str | None = None
    score: float | None = None

    if line1 in spec.label_to_score:
        label = line1
        score = spec.label_to_score[line1]
    elif token in spec.label_to_score and (
        line1 == token or re.fullmatch(rf"{re.escape(token)}\s*\(\s*[0-9.]+\s*\)", line1)
    ):
        label = token
        score = spec.label_to_score[token]
    elif spec.mode == "pointwise":
        # Also accept exact discrete numeric anchor (0.0 / 0.25 / 0.5 / 0.75 / 1.0).
        try:
            numeric = float(line1)
        except ValueError:
            numeric = -1.0
        if numeric in POINTWISE_ANCHORS:
            score = numeric
            for lbl, val in spec.label_to_score.items():
                if val == numeric:
                    label = lbl
                    break

    if label is None or score is None:
        allowed = " | ".join(spec.label_to_score.keys())
        return ParsedJudgement(
            valid=False,
            rubric=rubric_name,
            label=None,
            score=None,
            rationale="",
            error=f"Invalid Line 1 label {lines[0]!r}; expected one of: {allowed}",
        )

    m = _RATIONALE_PREFIX_RE.match(lines[1])
    if not m or not m.group(1).strip():
        return ParsedJudgement(
            valid=False,
            rubric=rubric_name,
            label=label,
            score=score,
            rationale="",
            error=f"Line 2 must start with 'RATIONALE: <text>'; got {lines[1]!r}",
        )

    return ParsedJudgement(
        valid=True,
        rubric=rubric_name,
        label=label,
        score=score,
        rationale=m.group(1).strip(),
        error=None,
    )


def invert_sxs_label(label: str) -> str:
    """Invert an SxS verdict when A and B positions were swapped for debiasing."""
    mapping = {
        "A_MUCH_BETTER": "B_MUCH_BETTER",
        "A_BETTER": "B_BETTER",
        "TIE": "TIE",
        "B_BETTER": "A_BETTER",
        "B_MUCH_BETTER": "A_MUCH_BETTER",
    }
    return mapping[label]
