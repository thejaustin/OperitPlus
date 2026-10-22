#!/usr/bin/env python3
"""OperitPlus fast local checks (runs on-device; needs `pip install --user hjson`).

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

Usage:
  bash scripts/dev/check.sh            # errors + summary
  bash scripts/dev/check.sh --verbose  # also list every missing-en map
  bash scripts/dev/check.sh FILE...    # only check the given files

Exit code is non-zero only on hard errors (unparseable Hjson/XML, duplicate keys).
Coverage gaps are reported but never fail the run.
"""
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    import hjson
except ModuleNotFoundError:
    sys.exit("missing python package: pip install --user hjson")

# Check the worktree we're run from (fork main or an upstream-PR worktree),
# not the one this script lives in.
ROOT = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], check=True,
                           capture_output=True, text=True).stdout.strip())
PACKAGES = ROOT / "app/src/main/assets/packages"
EXAMPLES = ROOT / "examples"
RES = ROOT / "app/src/main/res"
METADATA_RE = re.compile(r"/\*\s*METADATA\s*(\{.*?\})\s*\*/", re.S)
MANIFEST_NAMES = ("manifest.json", "manifest.hjson")
LOCALIZED_KEYS = ("display_name", "description")

errors = []
missing_en = []


def walk_localized(node, where, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else key
            if key in LOCALIZED_KEYS:
                if isinstance(value, str):
                    if re.search(r"[一-鿿]", value):
                        missing_en.append(f"{where}: {here} is a plain zh string")
                elif isinstance(value, dict) and "en" not in value:
                    missing_en.append(f"{where}: {here} has no 'en' ({sorted(value)})")
            walk_localized(value, where, here)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            walk_localized(item, where, f"{path}[{i}]")


def check_package_js(path):
    rel = path.relative_to(ROOT)
    match = METADATA_RE.search(path.read_text(encoding="utf-8"))
    if not match:
        errors.append(f"{rel}: no /* METADATA {{...}} */ header")
        return
    try:
        walk_localized(hjson.loads(match.group(1)), rel)
    except hjson.HjsonDecodeError as e:
        errors.append(f"{rel}: METADATA Hjson invalid: {e}")


def check_manifest(path):
    rel = path.relative_to(ROOT)
    try:
        walk_localized(hjson.loads(path.read_text(encoding="utf-8")), rel)
    except hjson.HjsonDecodeError as e:
        errors.append(f"{rel}: invalid Hjson: {e}")


def load_strings(path):
    rel = path.relative_to(ROOT)
    try:
        tree = ET.parse(path)
    except ET.ParseError as e:
        errors.append(f"{rel}: XML invalid: {e}")
        return None
    names, seen = set(), set()
    for el in tree.getroot():
        name = el.get("name")
        if name is None:
            continue
        if name in seen:
            errors.append(f"{rel}: duplicate key '{name}'")
        seen.add(name)
        if el.get("translatable") != "false":
            names.add(name)
    return names


def check_strings(paths):
    base_path = RES / "values/strings.xml"
    base = load_strings(base_path)
    rows = []
    for path in paths:
        if path == base_path:
            continue
        keys = load_strings(path)
        if base and keys is not None:
            pct = 100 * len(keys & base) / len(base)
            rows.append(f"  {path.parent.name:<14} {len(keys & base):>6}/{len(base)}  {pct:5.1f}%")
    return rows


def main(argv):
    verbose = "--verbose" in argv
    targets = [Path(a).resolve() for a in argv if not a.startswith("--")]
    if targets:
        js = [p for p in targets if p.parent == PACKAGES and p.suffix == ".js"]
        manifests = [p for p in targets if p.name in MANIFEST_NAMES and EXAMPLES in p.parents]
        strings = [p for p in targets if p.name == "strings.xml" and p.parent.parent == RES]
    else:
        js = sorted(PACKAGES.glob("*.js"))
        manifests = sorted(p for name in MANIFEST_NAMES for p in EXAMPLES.glob(f"*/{name}"))
        strings = sorted(RES.glob("values*/strings.xml"))

    for p in js:
        check_package_js(p)
    for p in manifests:
        check_manifest(p)
    coverage = check_strings(strings) if strings else []

    for e in errors:
        print(f"ERROR {e}")
    if coverage:
        print("strings.xml coverage vs values/ (zh):")
        print("\n".join(coverage))
    if missing_en:
        print(f"{len(missing_en)} localized-text map(s) without 'en' (non-zh users see Chinese)")
        if verbose:
            print("\n".join(f"  {m}" for m in missing_en))
    print(f"checked {len(js)} package(s), {len(manifests)} manifest(s), {len(strings)} strings.xml; "
          f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
