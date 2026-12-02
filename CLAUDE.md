# OperitPlus — Claude Code Guidelines

Fork of [AAswordman/Operit](https://github.com/AAswordman/Operit) (LGPL-3.0), an on-device Android AI agent.
Fork: github.com/thejaustin/OperitPlus. Focus: **localization**, meaning hardcoded Chinese in the app and
automated translation of the mostly Chinese plugin/market ecosystem. Requested repeatedly by
@BuddhaDiedLaughing: first on ShizukuPlus#488 (2026-09-20, "a polished Operit fork with better English
localization"), again on #628 (2026-10-21, adding automated plugin translation). They offered to
collaborate and test on an S24. **English comes first**, then other locales.

Read `AI_DEVLOG.md` at session start and update it before ending a session.
Upstream's `AGENTS.md` (Chinese) is binding too. Its rules are restated in English below. **Never edit
upstream's `AGENTS.md`**, because every sync would conflict.

## Branch model: keep divergence minimal and upstream by default

| Branch | Base | Contains |
|--------|------|----------|
| `main` (fork) | `upstream/main` + merges | Fork-only files (this file, `AI_DEVLOG.md`, `scripts/dev/`, `.claude/`) and Plus-only features |
| `feat/… fix/… docs/… ci/… refactor/… test/…` | **`upstream/dev`** | Work meant for an upstream PR. No fork-only files |

- Most localization work (adding `en` to plugin metadata, filling `values-*` gaps, extracting hardcoded
  strings) is upstreamable. **Default to an upstream PR branch.** Only keep a change fork-only when
  upstream wouldn't want it.
- Cut PR branches with `bash scripts/dev/pr-branch.sh feat/short-name`. It creates a **git worktree** at
  `~/projects/OperitPlus-wt/feat-short-name` from `upstream/dev` and enforces upstream's naming. Upstream
  PRs target **`dev`**, not `main`, and use their PR template. Don't put agent/model/person names in
  branch names (upstream rule).
- **Never `git switch` the main checkout to a PR branch.** Fork-only files don't exist on `upstream/dev`,
  so switching deletes CLAUDE.md, the hook, and `scripts/dev/` from the working tree. Use the worktree,
  and run the checker there as `bash ~/projects/OperitPlus/scripts/dev/check.sh` (it checks the cwd's repo).
- Each worktree is ~150 MB and disk is tight. Remove it once the PR merges:
  `git worktree remove ../OperitPlus-wt/<dir> && git branch -d <name>`.
- Never cut a PR branch from fork `main`, or fork tooling leaks into the PR.
- Sync with `bash scripts/dev/sync-upstream.sh`. It merges and never rebases fork `main`.
- `CLAUDE.md` and `.claude` are in upstream's `.gitignore`. On fork `main` they are tracked via
  `git add -f`. Don't edit `.gitignore` to change that.

## Build / check

A full APK build is **CI-only** (`.github/workflows/android-build.yml`: JDK 21, NDK, Rust for
`tools/native_ripgrep`, native deps for llama.cpp/MNN/QuickJS). Disk on this device is tight (~2 GB free),
so don't attempt local Gradle builds. Upstream's AGENTS.md also says not to build/compile/test unless the
user asks.

| Task | Command |
|------|---------|
| Fast local check (plugin metadata Hjson, manifests, strings.xml XML + dup keys, locale coverage, missing-`en` report) | `bash scripts/dev/check.sh` (`--verbose` lists every missing-`en` map) |
| Check specific files | `bash scripts/dev/check.sh path/to/file ...` |
| Hardcoded Chinese literals in Kotlin | `rg -n '"[^"]*[\x{4e00}-\x{9fff}]' --glob '*.kt' app/src/main/java` |
| Upstream string tooling | `tools/string/` (`check_strings.py`, `fill_missing_translations.py` uses an OpenAI-compatible API from `tools/github/.env`). Read before writing new tooling |

`check.sh` needs `pip install --user hjson` (already installed here). The `.claude/settings.json`
PostToolUse hook runs it after every Edit/Write, and an `ERROR` line in its output means fix before
committing.

## Upstream AGENTS.md rules (binding, English summary)

- **No fallback/兜底 code.** Upstream forbids "if X fails, degrade to Y", "prefer A then B" and default
  safety nets unless the user explicitly asks. Find the real cause instead. This is enforced strictly
  in upstream review.
- Don't run compile/build/test commands unless the user asks.
- When a user-facing interface changes: if the old one shipped in a release, keep backward compatibility.
  If it never shipped, remove the old approach completely.
- Keep docs updated alongside code (`docs/doc-src/before_docing.md`). When debugging, leave comments
  explaining *why* a change was made.
- TypeScript: never widen hook-determined types to `unknown`/`any`/nullable unions, no `String(x ?? …)`
  coercion. For `string | undefined`, use `?? ""` or an `if`, never `as string`. Log caught TS errors.
- Don't edit code files with PowerShell (encoding corruption). Use `rg` for search.

## Localization facts

- `values/strings.xml` is the **zh default**. `values-en` and 6 other locales are ~97–100% covered.
  `values-ja` is ~4%.
- Plugin metadata (`display_name`, `description`, per-tool/param `description`) is a `LocalizedText`
  map (`core/tools/ToolPackage.kt`). `resolve()` tries the user's language, then `default`, then `en`,
  then `zh`. A plain string, or a map without `en`, therefore shows Chinese to **every** non-zh user.
- Script packages (`app/src/main/assets/packages/*.js`) carry a `/* METADATA {...} */` header parsed
  as **Hjson** (`org.hjson`), so unquoted keys and trailing commas are valid. ToolPkgs use
  `manifest.json` or `manifest.hjson`.
- Market is GitHub-forge based (`ui/features/packages/market/`). Community plugins are the mostly
  Chinese part.
- Not every CJK literal in Kotlin is UI. AI prompts and logs may be deliberately zh. Check before
  extracting.

## Fork Identity, CI, and Translation Architecture (Decided 2026-12-02)

- **Side-by-side install identity**: `applicationId = "com.ai.assistance.operit.plus"` (while keeping
  `namespace = "com.ai.assistance.operit"` so Kotlin imports stay upstream-compatible). App names are
  overridden per buildType (`OperitPlus`, `OperitPlus Debug`, `OperitPlus Clone`, `OperitPlus Nightly`)
  via `resValue` in `app/build.gradle.kts`, and `shortcuts.xml` is overlaid for `main`, `debug`, and
  `clone`.
- **Versioning & CI**: Base version tracks synced upstream (`1.12.2+2`) with `-p<N>` fork patch suffix
  (`1.12.2+2-p1`). Rotation signing in `app/build.gradle.kts` is guarded on `APK_ROTATION_LINEAGE_FILE`,
  `.github/workflows/android-build.yml` runs on `main` and `feat/*` (plus `workflow_dispatch`), and
  `.github/workflows/operitplus-i18n-eval.yml` runs fast Python i18n + Stax offline eval checks.
- **Translation architecture**: Both paths are implemented — explicit opt-in runtime Market &
  installed-plugin translation overlay (`data/localization/`, backed by `FunctionType.TRANSLATION`,
  persistent LRU cache, and Stax Tier-1 `TranslationHeuristics` post-validation; zero silent fallbacks,
  never mutating source plugins) on the fork, plus an upstreamable publish-time auto-localization helper
  in `OperitPlus-wt/feat-publish-auto-localize`.
- **Stax Eval & Model Audit**: `tools/eval/` provides offline heuristics + Stax Apache-2.0 anchored
  rubrics/SxS benchmarking (`python3 tools/eval/run_eval.py --offline`), and bundled
  `stax_model_audit.js` provides on-device heuristics, autorater prompts, and SxS comparison tools.

## Environment and cross-project rules

- Clone is blobless (`--filter=blob:none`). Submodules are **not** initialized. `terminal` can be inited
  if needed, but `tools/hotbuild/OperitNightlyRelease` is SSH-only, so never use `--recurse-submodules`.
- `command grep`, not `grep` (ugrep crashes). Use `rg`/`fd`, `repomap`, and `gdt`. Slice-read the large files:
  many Kotlin files here are thousands of lines, and `values*/strings.xml` are about 700 KB each.
- Stage files by name (never `git add -A`). Never amend published commits. Never `--no-verify`.
- **Never push without the user saying so**, and batch commits before pushing.
- Changelog/release notes: user-facing only. No dev-env, AI-tool, or PRoot/Termux details.
- Fork versioning: never bump the base version to match upstream without merging all of upstream. Patch
  builds use `-p<N>`.
- GitHub replies to other users: **ask first** whether the user wants to write it themselves. If they
  want an AI reply, write it as the agent with the Claude co-developed badge, never signed "(the human)".
  Never post without approval.
- Advisor checkpoints: before locking a multi-file plan, when the same error recurs twice, and before
  committing/declaring done.
