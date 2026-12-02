#!/usr/bin/env python3
"""OperitPlus fast local i18n & Stax Tier-1 guardrails (runs on-device; needs `hjson`).

Validates the parts of the repo we can check without a full Gradle/NDK build:
  1. Bundled script packages (app/src/main/assets/packages/*.js): the
     /* METADATA {...} */ header parses as Hjson (the app uses org.hjson, so
     unquoted keys and trailing commas are valid).
  2. ToolPkg manifests (examples/*/manifest.json|hjson): parse as Hjson.
  3. Android string resources (app/src/main/res/values*/strings.xml): parse as XML,
     no duplicate keys, and per-locale coverage vs the default (zh) values/.
  4. Localized-text maps ("display_name"/"description"): report which ones lack
     an "en" key, since LocalizedText.resolve() falls back default -> en -> zh,
     so a missing "en" means every non-zh user sees Chinese.
  5. Stax Tier-1 deterministic guardrails:
     a. Placeholder parity: printf (%s, %1$d, %2$.1f, ...) and brace ({var})
        placeholders compared between values/strings.xml and values-*/strings.xml.
     b. Leftover CJK detection: unintended CJK in values-en/strings.xml and in
        "en" fields of LocalizedText maps (excluding intentional language names).
     c. Kotlin hardcoded CJK audit (--audit-kt): scans app/src/main/java for
        non-comment Kotlin string literals containing CJK and classifies them
        into ui, prompt, and log_or_internal, reporting top UI hotspots.

Usage:
  bash scripts/dev/check.sh                    # errors + summary
  bash scripts/dev/check.sh --verbose          # also list warnings/gaps
  bash scripts/dev/check.sh --check-placeholders
  bash scripts/dev/check.sh --strict           # non-zero exit on warnings too
  python3 scripts/dev/check_i18n.py --audit-kt # audit hardcoded CJK in Kotlin
  bash scripts/dev/check.sh FILE...            # only check the given files

Exit code is non-zero on hard errors (unparseable Hjson/XML, duplicate keys),
or on any Tier-1 warning when --strict is passed.
"""
from __future__ import annotations

import argparse
import re
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

try:
    import hjson
except ModuleNotFoundError:
    sys.exit("missing python package: pip install --user hjson")

# Avoid noisy BrokenPipeError tracebacks when piped to `head` etc.
if hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

# Check the worktree we're run from (fork main or an upstream-PR worktree),
# not the one this script lives in.
ROOT = Path(
    subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
)
PACKAGES = ROOT / "app/src/main/assets/packages"
EXAMPLES = ROOT / "examples"
RES = ROOT / "app/src/main/res"
JAVA_SRC = ROOT / "app/src/main/java"

METADATA_RE = re.compile(r"/\*\s*METADATA\s*(\{.*?\})\s*\*/", re.S)
MANIFEST_NAMES = ("manifest.json", "manifest.hjson")
LOCALIZED_KEYS = ("display_name", "description")

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Printf-style placeholders (including positional %1$s, flags/precision %2$.1f,
# and malformed grouping like %,1f so broken specifiers surface as mismatches).
PRINTF_RE = re.compile(r"%(?:(\d+)\$)?([-#+ 0,(]*\d*(?:\.\d+)?[a-zA-Z%])")
BRACE_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*|\d+)\}")

# Intentional language names allowed in English strings/maps.
INTENTIONAL_LANGUAGE_NAMES = (
    "简体中文",
    "繁体中文",
    "繁體中文",
    "中文",
    "日本語",
    "한국어",
    "粵語",
    "粤语",
    "漢語",
    "汉语",
)
INTENTIONAL_LANG_RE = re.compile(
    "|".join(re.escape(w) for w in sorted(INTENTIONAL_LANGUAGE_NAMES, key=len, reverse=True))
)

# Heuristics for --audit-kt classification.
KT_LOG_RE = re.compile(
    r"\b(?:AppLogger|Log|Timber|Logger)\s*\.\s*[vwidfe]\w*\s*\("
    r"|\bprintln\s*\(|\bprint\s*\("
    r"|\bTAG\b"
    r"|\b(?:IllegalArgument|IllegalState|Runtime|UnsupportedOperation|Security|IO)?Exception\s*\("
    r"|\b(?:require|check|error)\s*\("
    r"|\bRegex\s*\(|Pattern\.compile\s*\(",
)
KT_PROMPT_RE = re.compile(
    r"\b(?:SystemPrompt|Prompt|systemPrompt|promptTemplate|toolPrompt|functionalPrompt)\w*",
)
KT_UI_RE = re.compile(
    r"\b(?:Text|Toast|Snackbar|AlertDialog|Dialog|Button|OutlinedButton|TextButton"
    r"|DropdownMenuItem|TopAppBar|NavigationBarItem|Tab)\s*\("
    r"|\bshowSnackbar\s*\(|\bshowToast\s*\("
    r"|\b(?:title|label|subtitle|summary|placeholder|hint|contentDescription"
    r"|snackbar|displayName|message|description)\s*=",
)


def has_unintended_cjk(text: str) -> bool:
    """Return True if text contains CJK outside intentional language names."""
    if not text or not CJK_RE.search(text):
        return False
    stripped = INTENTIONAL_LANG_RE.sub("", text)
    return bool(CJK_RE.search(stripped))


def extract_placeholders(text: str) -> tuple[Counter[str], Counter[str]]:
    """Extract (printf_counter, brace_counter) from a resource string."""
    if not text:
        return Counter(), Counter()
    printf = Counter(
        m.group(0)
        for m in PRINTF_RE.finditer(text)
        if m.group(0) != "%%"
    )
    brace = Counter(m.group(0) for m in BRACE_RE.finditer(text))
    return printf, brace


def _format_placeholder_summary(printf: Counter[str], brace: Counter[str]) -> str:
    items = sorted(printf.elements()) + sorted(brace.elements())
    return "[" + ", ".join(items) + "]" if items else "[]"


def _element_full_text(el: ET.Element) -> str:
    return "".join(el.itertext())


class Checker:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.missing_en: list[str] = []
        self.placeholder_mismatches: list[str] = []
        self.leftover_cjk: list[str] = []

    def walk_localized(self, node, where: Path, path: str = "") -> None:
        if isinstance(node, dict):
            # Check leftover CJK inside any LocalizedText "en" value.
            if "en" in node and isinstance(node["en"], str):
                en_val = node["en"]
                if has_unintended_cjk(en_val):
                    snippet = en_val.replace("\n", "\\n")
                    if len(snippet) > 90:
                        snippet = snippet[:87] + "..."
                    here = f"{path}.en" if path else "en"
                    self.leftover_cjk.append(f"{where}: {here}: {snippet!r}")

            for key, value in node.items():
                here = f"{path}.{key}" if path else key
                if key in LOCALIZED_KEYS:
                    if isinstance(value, str):
                        if CJK_RE.search(value):
                            self.missing_en.append(f"{where}: {here} is a plain zh string")
                    elif isinstance(value, dict) and "en" not in value:
                        self.missing_en.append(
                            f"{where}: {here} has no 'en' ({sorted(value)})"
                        )
                self.walk_localized(value, where, here)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                self.walk_localized(item, where, f"{path}[{i}]")

    def check_package_js(self, path: Path) -> None:
        rel = path.relative_to(ROOT)
        match = METADATA_RE.search(path.read_text(encoding="utf-8"))
        if not match:
            self.errors.append(f"{rel}: no /* METADATA {{...}} */ header")
            return
        try:
            self.walk_localized(hjson.loads(match.group(1)), rel)
        except hjson.HjsonDecodeError as e:
            self.errors.append(f"{rel}: METADATA Hjson invalid: {e}")

    def check_manifest(self, path: Path) -> None:
        rel = path.relative_to(ROOT)
        try:
            self.walk_localized(hjson.loads(path.read_text(encoding="utf-8")), rel)
        except hjson.HjsonDecodeError as e:
            self.errors.append(f"{rel}: invalid Hjson: {e}")

    def load_strings(self, path: Path) -> tuple[set[str], dict[str, str]] | None:
        """Parse strings.xml -> (translatable_names, key_to_text_map)."""
        rel = path.relative_to(ROOT)
        try:
            tree = ET.parse(path)
        except ET.ParseError as e:
            self.errors.append(f"{rel}: XML invalid: {e}")
            return None

        names: set[str] = set()
        seen: set[str] = set()
        texts: dict[str, str] = {}

        for el in tree.getroot():
            name = el.get("name")
            if name is None:
                continue
            if name in seen:
                self.errors.append(f"{rel}: duplicate key '{name}'")
            seen.add(name)
            translatable = el.get("translatable") != "false"
            if translatable:
                names.add(name)
            if el.tag == "string":
                texts[name] = _element_full_text(el)
            elif el.tag == "plurals":
                for item in el.findall("item"):
                    qty = item.get("quantity", "")
                    texts[f"{name}[{qty}]"] = _element_full_text(item)
        return names, texts

    def check_strings(self, paths: list[Path]) -> list[str]:
        base_path = RES / "values/strings.xml"
        base_loaded = self.load_strings(base_path) if base_path.exists() else None
        base_keys = base_loaded[0] if base_loaded else None
        base_texts = base_loaded[1] if base_loaded else {}

        rows: list[str] = []
        for path in paths:
            if path == base_path:
                continue
            loaded = self.load_strings(path)
            if loaded is None:
                continue
            keys, texts = loaded
            locale = path.parent.name

            if base_keys:
                pct = 100 * len(keys & base_keys) / len(base_keys)
                rows.append(
                    f"  {locale:<14} {len(keys & base_keys):>6}/{len(base_keys)}  {pct:5.1f}%"
                )

            # Tier-1a: Placeholder parity vs values/strings.xml
            if base_texts:
                for key, loc_val in texts.items():
                    base_val = base_texts.get(key)
                    if base_val is None:
                        continue
                    bp, bb = extract_placeholders(base_val)
                    lp, lb = extract_placeholders(loc_val)
                    if bp != lp or bb != lb:
                        self.placeholder_mismatches.append(
                            f"{locale}/strings.xml: {key}: "
                            f"base={_format_placeholder_summary(bp, bb)} "
                            f"vs {locale}={_format_placeholder_summary(lp, lb)}"
                        )

            # Tier-1b: Leftover CJK in values-en/strings.xml
            if locale == "values-en":
                for key, loc_val in texts.items():
                    base_key = key.split("[", 1)[0]
                    if base_keys is not None and base_key not in keys:
                        continue  # translatable="false"
                    if has_unintended_cjk(loc_val):
                        snippet = loc_val.strip().replace("\n", "\\n")
                        if len(snippet) > 90:
                            snippet = snippet[:87] + "..."
                        self.leftover_cjk.append(
                            f"values-en/strings.xml: {key}: {snippet!r}"
                        )
        return rows


def extract_kotlin_string_literals(source: str) -> list[tuple[int, str]]:
    """Extract non-comment Kotlin string literals as (1-based line_no, literal_text).

    Handles // line comments, nested /* ... */ block comments, escaped quotes in
    "..." strings, and triple-quoted raw strings.
    """
    results: list[tuple[int, str]] = []
    n = len(source)
    i = 0
    line = 1
    while i < n:
        ch = source[i]
        if ch == "\n":
            line += 1
            i += 1
            continue

        # Single-line comment
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            nl = source.find("\n", i + 2)
            if nl == -1:
                break
            line += 1
            i = nl + 1
            continue

        # Nested block comment
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if source[i] == "\n":
                    line += 1
                    i += 1
                elif source[i] == "/" and i + 1 < n and source[i + 1] == "*":
                    depth += 1
                    i += 2
                elif source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            continue

        # Character literal (avoid treating '"' as start of string)
        if ch == "'":
            i += 1
            if i < n and source[i] == "\\":
                i += 2
            elif i < n:
                i += 1
            if i < n and source[i] == "'":
                i += 1
            continue

        # Triple-quoted raw string
        if ch == '"' and source[i : i + 3] == '"""':
            start_line = line
            i += 3
            start = i
            end = source.find('"""', i)
            if end == -1:
                text = source[start:]
                line += text.count("\n")
                results.append((start_line, text))
                break
            text = source[start:end]
            line += text.count("\n")
            results.append((start_line, text))
            i = end + 3
            continue

        # Standard double-quoted string
        if ch == '"':
            start_line = line
            i += 1
            buf: list[str] = []
            while i < n:
                c = source[i]
                if c == "\\":
                    if i + 1 < n:
                        buf.append(source[i : i + 2])
                        if source[i + 1] == "\n":
                            line += 1
                        i += 2
                    else:
                        i += 1
                elif c == '"':
                    i += 1
                    break
                elif c == "\n":
                    line += 1
                    i += 1
                    break
                else:
                    buf.append(c)
                    i += 1
            results.append((start_line, "".join(buf)))
            continue

        i += 1
    return results


def classify_kt_literal(rel_path: str, lines: list[str], line_no: int) -> str:
    """Heuristically classify a Kotlin CJK literal into ui | prompt | log_or_internal."""
    idx = line_no - 1
    cur_line = lines[idx] if 0 <= idx < len(lines) else ""
    prev_line = lines[idx - 1] if idx - 1 >= 0 else ""
    window = "\n".join(lines[max(0, idx - 2) : min(len(lines), idx + 2)])
    path_lower = rel_path.lower()

    # 1. Explicit logging / exception / regex lines win even inside ui/ files.
    if KT_LOG_RE.search(cur_line) or KT_LOG_RE.search(prev_line):
        return "log_or_internal"

    # 2. Prompt files or prompt-named definitions.
    if "prompt" in path_lower or KT_PROMPT_RE.search(window):
        return "prompt"

    # 3. UI files or explicit UI composables / fields.
    is_ui_path = "/ui/" in f"/{path_lower}"
    if KT_UI_RE.search(window):
        return "ui"
    if is_ui_path:
        # Exclude obvious keyword/emotion dictionaries or internal maps if not UI widgets.
        if re.search(r"(?:keywords|regex|pattern|\btag\b)", cur_line, re.IGNORECASE):
            return "log_or_internal"
        return "ui"

    return "log_or_internal"


def run_audit_kt(targets: list[Path], verbose: bool = False, top_n: int = 25) -> int:
    """Scan Kotlin sources for non-comment hardcoded CJK string literals."""
    if targets:
        kt_files = sorted(p for p in targets if p.suffix == ".kt" and p.exists())
    else:
        kt_files = sorted(JAVA_SRC.rglob("*.kt")) if JAVA_SRC.exists() else []

    category_totals: Counter[str] = Counter()
    per_file_counts: dict[str, Counter[str]] = defaultdict(Counter)
    per_file_samples: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    files_with_cjk = 0

    for path in kt_files:
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if not CJK_RE.search(content):
            continue

        literals = extract_kotlin_string_literals(content)
        cjk_literals = [(ln, lit) for ln, lit in literals if CJK_RE.search(lit)]
        if not cjk_literals:
            continue

        files_with_cjk += 1
        rel = str(path.relative_to(ROOT))
        lines = content.splitlines()
        for ln, lit in cjk_literals:
            cat = classify_kt_literal(rel, lines, ln)
            category_totals[cat] += 1
            per_file_counts[rel][cat] += 1
            if len(per_file_samples[rel]) < 3 and cat == "ui":
                snippet = lit.strip().replace("\n", "\\n")
                if len(snippet) > 70:
                    snippet = snippet[:67] + "..."
                per_file_samples[rel].append((ln, cat, snippet))

    total_literals = sum(category_totals.values())
    print("Kotlin hardcoded CJK audit (non-comment string literals):")
    print(
        f"  scanned {len(kt_files)} .kt file(s); {files_with_cjk} file(s) with "
        f"{total_literals} CJK literal(s)"
    )
    print(
        f"  breakdown: ui={category_totals['ui']}, "
        f"prompt={category_totals['prompt']}, "
        f"log_or_internal={category_totals['log_or_internal']}"
    )

    ui_hotspots = sorted(
        ((counts["ui"], sum(counts.values()), rel) for rel, counts in per_file_counts.items() if counts["ui"] > 0),
        key=lambda item: (-item[0], -item[1], item[2]),
    )
    print(f"\nTop UI localization hotspots ({len(ui_hotspots)} file(s) with UI CJK):")
    for ui_cnt, tot_cnt, rel in ui_hotspots[: (top_n if not verbose else 50)]:
        print(f"  {ui_cnt:>4} ui ({tot_cnt:>4} total)  {rel}")
        if verbose:
            for ln, _cat, snippet in per_file_samples[rel]:
                print(f"      L{ln}: {snippet!r}")

    prompt_hotspots = sorted(
        ((counts["prompt"], rel) for rel, counts in per_file_counts.items() if counts["prompt"] > 0),
        key=lambda item: (-item[0], item[1]),
    )
    if prompt_hotspots:
        print(f"\nTop Prompt CJK files ({len(prompt_hotspots)} file(s)):")
        for p_cnt, rel in prompt_hotspots[:8]:
            print(f"  {p_cnt:>4} prompt          {rel}")

    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="OperitPlus fast i18n & Stax Tier-1 deterministic guardrails.",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="List every missing-en map, placeholder mismatch, and leftover CJK entry.",
    )
    parser.add_argument(
        "--check-placeholders",
        action="store_true",
        help="Print all printf/brace placeholder mismatches between values/ and locales.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any Tier-1 warning (missing-en, placeholder mismatch, leftover CJK) is found.",
    )
    parser.add_argument(
        "--audit-kt",
        action="store_true",
        help="Audit app/src/main/java for non-comment Kotlin string literals containing CJK.",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Optional specific files to check.",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    targets = [Path(a).resolve() for a in args.files]

    if args.audit_kt:
        return run_audit_kt(targets, verbose=args.verbose)

    if targets:
        js = [p for p in targets if p.parent == PACKAGES and p.suffix == ".js"]
        manifests = [p for p in targets if p.name in MANIFEST_NAMES and EXAMPLES in p.parents]
        strings = [p for p in targets if p.name == "strings.xml" and p.parent.parent == RES]
    else:
        js = sorted(PACKAGES.glob("*.js")) if PACKAGES.exists() else []
        manifests = (
            sorted(p for name in MANIFEST_NAMES for p in EXAMPLES.glob(f"*/{name}"))
            if EXAMPLES.exists()
            else []
        )
        strings = sorted(RES.glob("values*/strings.xml")) if RES.exists() else []

    checker = Checker()
    for p in js:
        checker.check_package_js(p)
    for p in manifests:
        checker.check_manifest(p)
    coverage = checker.check_strings(strings) if strings else []

    for e in checker.errors:
        print(f"ERROR {e}")
    if coverage:
        print("strings.xml coverage vs values/ (zh):")
        print("\n".join(coverage))

    if checker.missing_en:
        print(
            f"{len(checker.missing_en)} localized-text map(s) without 'en' "
            "(non-zh users see Chinese)"
        )
        if args.verbose:
            print("\n".join(f"  {m}" for m in checker.missing_en))

    if checker.placeholder_mismatches:
        print(
            f"{len(checker.placeholder_mismatches)} placeholder mismatch(es) "
            "vs values/strings.xml"
        )
        if args.verbose or args.check_placeholders:
            print("\n".join(f"  {m}" for m in checker.placeholder_mismatches))

    if checker.leftover_cjk:
        print(
            f"{len(checker.leftover_cjk)} English string(s) with leftover CJK"
        )
        if args.verbose:
            print("\n".join(f"  {m}" for m in checker.leftover_cjk))

    warning_count = (
        len(checker.missing_en)
        + len(checker.placeholder_mismatches)
        + len(checker.leftover_cjk)
    )
    print(
        f"checked {len(js)} package(s), {len(manifests)} manifest(s), "
        f"{len(strings)} strings.xml; {len(checker.errors)} error(s), "
        f"{warning_count} warning(s)"
    )

    if checker.errors:
        return 1
    if args.strict and warning_count > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
