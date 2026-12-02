#!/usr/bin/env python3
"""Stax Tier-1 deterministic heuristics for ZH->EN localization evaluation.

Zero-cost, stdlib-only programmatic checks designed to catch structural and
faithfulness regressions before invoking an LLM-as-a-Judge autorater:
  1. Printf (%s, %1$d, %2$.1f) and brace ({var}) placeholder parity
  2. Code block, inline code span, URL, and tool/API identifier preservation
  3. Android XML and ToolPkg Hjson escaping validity
  4. Zero unintended CJK ideographs or fullwidth CJK punctuation in English
  5. Sensible ZH->EN length ratio (detects truncation or hallucinated essays)

Returns a strict binary score (1.0 if zero error-severity issues, else 0.0)
plus a structured list of issues and diagnostic metrics.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

CJK_IDEOGRAPH_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
CJK_PUNCT_RE = re.compile(r"[，。、；：！？《》【】「」『』（）“”]")

INTENTIONAL_LANGUAGE_NAMES = (
    "简体中文",
    "繁体中文",
    "繁體中文",
    "中文",
    "日本語",
    "한국어",
    "粵語",
    "粤语",
)

# Printf specifiers (e.g., %s, %1$d, %2$.1f, %,1f) excluding literal %%.
PRINTF_RE = re.compile(r"%(?:(\d+)\$)?([-#+ 0,(]*\d*(?:\.\d+)?[a-zA-Z%])")
BRACE_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*|\d+)\}")

FENCED_CODE_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
URL_RE = re.compile(r"https?://[^\s<>\"'）\)】\]。，,;]+")

# Technical identifiers that must not be translated away when present in source.
SNAKE_IDENT_RE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")
DOTTED_API_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9_]*\.[A-Za-z][A-Za-z0-9_.]+\b")
FILE_EXT_RE = re.compile(r"\.[a-z0-9]{2,8}\b")

# Common Android XML unescaped apostrophe detector (ignores \' and attr values).
UNESCAPED_APOS_RE = re.compile(r"(?<!\\)'")
XML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class HeuristicIssue:
    check: str
    severity: str  # "error" | "warning"
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HeuristicResult:
    score: float  # 1.0 (pass) or 0.0 (fail)
    passed: bool
    issues: list[HeuristicIssue] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def error_checks(self) -> list[str]:
        return sorted({i.check for i in self.issues if i.severity == "error"})

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "passed": self.passed,
            "issues": [i.to_dict() for i in self.issues],
            "metrics": self.metrics,
        }


def extract_placeholders(text: str) -> tuple[Counter[str], Counter[str]]:
    """Return (printf_counter, brace_counter) for a string."""
    if not text:
        return Counter(), Counter()
    printf = Counter(
        m.group(0) for m in PRINTF_RE.finditer(text) if m.group(0) != "%%"
    )
    brace = Counter(m.group(0) for m in BRACE_RE.finditer(text))
    return printf, brace


def _strip_allowed_terms(text: str, extra_terms: Iterable[str] | None = None) -> str:
    terms = list(INTENTIONAL_LANGUAGE_NAMES)
    if extra_terms:
        terms.extend(t for t in extra_terms if t)
    if not terms:
        return text
    pattern = re.compile("|".join(re.escape(t) for t in sorted(set(terms), key=len, reverse=True)))
    return pattern.sub("", text)


def _strip_urls(text: str) -> str:
    return URL_RE.sub("", text)


def _strip_code(text: str) -> str:
    text = FENCED_CODE_RE.sub("", text)
    text = INLINE_CODE_RE.sub("", text)
    return text


def _check_placeholders(source: str, candidate: str, issues: list[HeuristicIssue]) -> dict[str, Any]:
    src_p, src_b = extract_placeholders(source)
    cand_p, cand_b = extract_placeholders(candidate)
    if src_p != cand_p:
        issues.append(
            HeuristicIssue(
                check="placeholder_printf",
                severity="error",
                message=(
                    f"Printf placeholder mismatch: source={sorted(src_p.elements())} "
                    f"vs candidate={sorted(cand_p.elements())}"
                ),
                details={
                    "source": sorted(src_p.elements()),
                    "candidate": sorted(cand_p.elements()),
                },
            )
        )
    if src_b != cand_b:
        issues.append(
            HeuristicIssue(
                check="placeholder_brace",
                severity="error",
                message=(
                    f"Brace placeholder mismatch: source={sorted(src_b.elements())} "
                    f"vs candidate={sorted(cand_b.elements())}"
                ),
                details={
                    "source": sorted(src_b.elements()),
                    "candidate": sorted(cand_b.elements()),
                },
            )
        )
    return {
        "placeholders_source": sorted(src_p.elements()) + sorted(src_b.elements()),
        "placeholders_candidate": sorted(cand_p.elements()) + sorted(cand_b.elements()),
    }


def _check_code_url_terms(
    source: str,
    candidate: str,
    expected_terms: Iterable[str] | None,
    issues: list[HeuristicIssue],
) -> dict[str, Any]:
    # 1. Fenced code blocks
    src_blocks = FENCED_CODE_RE.findall(source)
    cand_blocks = FENCED_CODE_RE.findall(candidate)
    if src_blocks:
        if len(src_blocks) != len(cand_blocks):
            issues.append(
                HeuristicIssue(
                    check="code_block_preservation",
                    severity="error",
                    message=(
                        f"Fenced code block count mismatch: source={len(src_blocks)} "
                        f"vs candidate={len(cand_blocks)}"
                    ),
                    details={"source_count": len(src_blocks), "candidate_count": len(cand_blocks)},
                )
            )
        else:
            for idx, ((s_lang, s_body), (c_lang, c_body)) in enumerate(
                zip(src_blocks, cand_blocks)
            ):
                if s_lang.strip().lower() != c_lang.strip().lower() or s_body.strip() != c_body.strip():
                    issues.append(
                        HeuristicIssue(
                            check="code_block_preservation",
                            severity="error",
                            message=f"Fenced code block #{idx + 1} was modified during translation",
                            details={
                                "index": idx,
                                "source_lang": s_lang.strip(),
                                "candidate_lang": c_lang.strip(),
                            },
                        )
                    )

    # 2. Inline code spans (outside fenced blocks)
    src_no_fence = FENCED_CODE_RE.sub("", source)
    cand_no_fence = FENCED_CODE_RE.sub("", candidate)
    src_inline = [m.group(1) for m in INLINE_CODE_RE.finditer(src_no_fence)]
    missing_inline = [tok for tok in src_inline if tok not in cand_no_fence]
    if missing_inline:
        issues.append(
            HeuristicIssue(
                check="inline_code_preservation",
                severity="error",
                message=f"Missing inline code span(s): {missing_inline}",
                details={"missing": missing_inline},
            )
        )

    # 3. URLs
    src_urls = [u.rstrip(".,;:)") for u in URL_RE.findall(source)]
    cand_urls = [u.rstrip(".,;:)") for u in URL_RE.findall(candidate)]
    missing_urls = [u for u in src_urls if u not in cand_urls]
    extra_urls = [u for u in cand_urls if u not in src_urls]
    if missing_urls:
        issues.append(
            HeuristicIssue(
                check="url_preservation",
                severity="error",
                message=f"URL(s) dropped or mangled: {missing_urls}",
                details={"missing": missing_urls, "candidate_urls": cand_urls},
            )
        )
    if extra_urls:
        issues.append(
            HeuristicIssue(
                check="url_preservation",
                severity="error",
                message=f"Hallucinated URL(s) not present in source: {extra_urls}",
                details={"extra": extra_urls},
            )
        )

    # 4. Technical tool/API names & explicit expected_terms
    src_prose = _strip_urls(_strip_code(source))
    auto_identifiers: set[str] = set()
    for ident in SNAKE_IDENT_RE.findall(src_prose):
        auto_identifiers.add(ident)
    for dotted in DOTTED_API_RE.findall(src_prose):
        # Skip version numbers or plain file extensions like .js / .toolpkg
        if not dotted[0].isdigit() and not FILE_EXT_RE.fullmatch(dotted):
            auto_identifiers.add(dotted)

    missing_auto = sorted(ident for ident in auto_identifiers if ident not in candidate)
    if missing_auto:
        issues.append(
            HeuristicIssue(
                check="tool_name_preservation",
                severity="error",
                message=f"Technical tool/API identifier(s) altered or dropped: {missing_auto}",
                details={"missing": missing_auto},
            )
        )

    missing_terms: list[str] = []
    if expected_terms:
        for term in expected_terms:
            if term and term not in candidate:
                # Allow case-insensitive match for plain lowercase words, exact for CamelCase/ALLCAPS
                if term.islower() and term.lower() in candidate.lower():
                    continue
                missing_terms.append(term)
        if missing_terms:
            issues.append(
                HeuristicIssue(
                    check="term_preservation",
                    severity="error",
                    message=f"Expected technical term(s) missing: {missing_terms}",
                    details={"missing": missing_terms},
                )
            )

    return {
        "fenced_blocks_source": len(src_blocks),
        "inline_code_source": len(src_inline),
        "urls_source": len(src_urls),
        "auto_identifiers_checked": sorted(auto_identifiers),
    }


def _check_format_escaping(candidate: str, fmt: str, issues: list[HeuristicIssue]) -> None:
    if fmt == "android_xml":
        # Validate XML fragment well-formedness (catches bare &, broken tags, etc.)
        try:
            ET.fromstring(f"<string>{candidate}</string>")
        except ET.ParseError as e:
            issues.append(
                HeuristicIssue(
                    check="xml_escaping",
                    severity="error",
                    message=f"Invalid Android XML string fragment: {e}",
                    details={"parse_error": str(e)},
                )
            )
            return

        # Android strings.xml requires \' for straight apostrophes outside "..." quoting.
        stripped = candidate.strip()
        is_double_quoted = len(stripped) >= 2 and stripped.startswith('"') and stripped.endswith('"')
        if not is_double_quoted:
            text_outside_tags = XML_TAG_RE.sub("", candidate)
            if UNESCAPED_APOS_RE.search(text_outside_tags):
                issues.append(
                    HeuristicIssue(
                        check="xml_escaping",
                        severity="error",
                        message="Unescaped apostrophe (') in Android XML string; use \\' or wrap in quotes",
                    )
                )

    elif fmt in ("hjson", "toolpkg_hjson"):
        # Check for raw disallowed control chars (excluding \n, \r, \t).
        bad_ctrl = [ord(ch) for ch in candidate if ord(ch) < 0x20 and ch not in ("\n", "\r", "\t")]
        if bad_ctrl:
            issues.append(
                HeuristicIssue(
                    check="hjson_escaping",
                    severity="error",
                    message=f"Disallowed control character(s) in Hjson value: {bad_ctrl}",
                    details={"codepoints": bad_ctrl},
                )
            )
        # Trailing odd backslash would corrupt a quoted Hjson string.
        trailing_bs = len(candidate) - len(candidate.rstrip("\\"))
        if trailing_bs % 2 == 1:
            issues.append(
                HeuristicIssue(
                    check="hjson_escaping",
                    severity="error",
                    message="Dangling trailing backslash in Hjson string value",
                )
            )
        # Closing block-comment sequence inside /* METADATA {...} */ breaks package headers.
        if "*/" in candidate:
            issues.append(
                HeuristicIssue(
                    check="hjson_escaping",
                    severity="error",
                    message="Contains '*/' which prematurely closes /* METADATA ... */ headers",
                )
            )


def _check_leftover_cjk(
    candidate: str,
    allow_cjk_terms: Iterable[str] | None,
    issues: list[HeuristicIssue],
) -> dict[str, Any]:
    cleaned = _strip_allowed_terms(candidate, allow_cjk_terms)
    ideographs = CJK_IDEOGRAPH_RE.findall(cleaned)
    cjk_punct = CJK_PUNCT_RE.findall(cleaned)
    if ideographs:
        issues.append(
            HeuristicIssue(
                check="leftover_cjk",
                severity="error",
                message=f"Leftover CJK ideograph(s) in English output: {''.join(ideographs[:20])!r}",
                details={"count": len(ideographs), "sample": "".join(ideographs[:20])},
            )
        )
    if cjk_punct:
        issues.append(
            HeuristicIssue(
                check="leftover_cjk_punctuation",
                severity="error",
                message=f"Fullwidth CJK punctuation leaked into English output: {''.join(cjk_punct[:10])!r}",
                details={"count": len(cjk_punct), "sample": "".join(cjk_punct[:10])},
            )
        )
    return {
        "cjk_ideographs_found": len(ideographs),
        "cjk_punctuation_found": len(cjk_punct),
    }


def _check_length_ratio(source: str, candidate: str, issues: list[HeuristicIssue]) -> dict[str, Any]:
    src_len = len(source.strip())
    cand_len = len(candidate.strip())
    if cand_len == 0:
        issues.append(
            HeuristicIssue(
                check="empty_output",
                severity="error",
                message="Candidate translation is empty",
            )
        )
        return {"source_len": src_len, "candidate_len": 0, "length_ratio": 0.0}

    ratio = cand_len / max(src_len, 1)
    cjk_count = len(CJK_IDEOGRAPH_RE.findall(source))
    cjk_share = cjk_count / max(src_len, 1)

    # Truncation threshold
    if src_len >= 12 and cjk_share >= 0.40 and cand_len < src_len * 0.65:
        issues.append(
            HeuristicIssue(
                check="length_truncation",
                severity="error",
                message=(
                    f"Likely truncated ZH->EN translation (ratio={ratio:.2f}, "
                    f"source={src_len} chars, candidate={cand_len} chars)"
                ),
                details={"ratio": round(ratio, 3), "source_len": src_len, "candidate_len": cand_len},
            )
        )
    elif src_len >= 20 and cand_len < src_len * 0.40:
        issues.append(
            HeuristicIssue(
                check="length_truncation",
                severity="error",
                message=(
                    f"Likely truncated translation (ratio={ratio:.2f}, "
                    f"source={src_len} chars, candidate={cand_len} chars)"
                ),
                details={"ratio": round(ratio, 3), "source_len": src_len, "candidate_len": cand_len},
            )
        )

    # Bloat / hallucinated essay threshold
    if src_len < 15:
        max_len = max(120, src_len * 10)
    elif src_len < 60:
        max_len = int(src_len * 6.5 + 45)
    else:
        max_len = int(src_len * 4.5 + 90)

    if cand_len > max_len:
        issues.append(
            HeuristicIssue(
                check="length_bloat",
                severity="error",
                message=(
                    f"Suspiciously long translation / possible hallucinated essay "
                    f"(candidate={cand_len} chars > limit={max_len}, source={src_len} chars, ratio={ratio:.2f})"
                ),
                details={
                    "ratio": round(ratio, 3),
                    "source_len": src_len,
                    "candidate_len": cand_len,
                    "max_len": max_len,
                },
            )
        )

    return {
        "source_len": src_len,
        "candidate_len": cand_len,
        "length_ratio": round(ratio, 3),
    }


def evaluate_translation(
    source: str,
    candidate: str,
    *,
    fmt: str = "plain",
    expected_terms: Iterable[str] | None = None,
    allow_cjk_terms: Iterable[str] | None = None,
) -> HeuristicResult:
    """Run all Stax Tier-1 deterministic heuristic checks on a single translation."""
    issues: list[HeuristicIssue] = []
    metrics: dict[str, Any] = {"format": fmt}

    metrics.update(_check_length_ratio(source, candidate, issues))
    if candidate.strip():
        metrics.update(_check_placeholders(source, candidate, issues))
        metrics.update(_check_code_url_terms(source, candidate, expected_terms, issues))
        _check_format_escaping(candidate, fmt, issues)
        metrics.update(_check_leftover_cjk(candidate, allow_cjk_terms, issues))

    has_error = any(i.severity == "error" for i in issues)
    return HeuristicResult(
        score=0.0 if has_error else 1.0,
        passed=not has_error,
        issues=issues,
        metrics=metrics,
    )
