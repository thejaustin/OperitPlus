# OperitPlus AI Dev Log

## 2026-10-21: Fork bootstrap

**Done**
- Forked AAswordman/Operit to thejaustin/OperitPlus. Cloned blobless to `~/projects/OperitPlus`, with
  `upstream` remote and `upstream/main` + `upstream/dev` fetched. Base: upstream `main` @ v1.12.2.
- Added fork foundation on `main`: `CLAUDE.md`, this log, `scripts/dev/{check.sh,check_i18n.py,
  sync-upstream.sh,pr-branch.sh}` (PR branches as worktrees off upstream/dev), and a `.claude/settings.json` PostToolUse hook that runs `check.sh`.

**Baseline measurements** (`bash scripts/dev/check.sh`, plus rg)
- strings.xml coverage vs zh `values/` (7717 keys): en 99.9%, es/ms/ro 97.9%, id/ko/pt-BR 96.9%,
  **ja 3.6%**.
- Bundled packages/manifests missing `en`: `assets/packages/automatic_ui_subagent.js` (description),
  `examples/context_limiter_c/manifest.json` (display_name + description, plain zh strings).
- Kotlin: ~3,050 non-comment lines with CJK string literals in `app/src/main/java` (522 files have any
  CJK). These are mixed UI text, AI prompts, and logs, and still need triage.

**Backlog (localization, roughly by size)**
1. Small upstream PRs: add `en` to the two packages above (`fix/` or `docs/` branch off upstream/dev).
2. Triage hardcoded CJK in Kotlin. Separate UI strings (extract to `strings.xml`) from prompts and logs.
   Start with whatever users hit most (settings, package manager, market screens).
3. `values-ja`: read `tools/string/fill_missing_translations.py` first. It already does LLM-based filling.
4. **Automated plugin translation**, the main OperitPlus goal. Options to decide with the user and
   @BuddhaDiedLaughing:
   - a. Install/browse-time: when a market plugin's `LocalizedText` lacks the user's language, translate
     the metadata with the user's configured model and cache it locally (plugin source untouched).
   - b. Publish-time: the market publish flow (`GitHubForgePublishService`, `RepoMarketPublishScreen`)
     offers to auto-fill `en` (and others) before upload, which fixes the ecosystem at the source.
     Probably upstreamable.
   - c. Also consider plugin *runtime* strings (Compose DSL UI text, tool output), not just metadata.
   Note the upstream no-fallback rule: design (a) as an explicit, user-visible "translated" state, not a
   silent fallback.
5. Decide on app identity (applicationId/name), versioning, and fork CI before any release.

**Gotchas found**
- METADATA headers are Hjson, not JSON. A strict JSON parser falsely flags 8 bundled packages.
- `CLAUDE.md` and `.claude` are upstream-gitignored. Track them on fork main with `git add -f`.
- Device disk is ~2 GB free, so full local builds are out. CI is the compile gate.


## 2026-12-02: Upstream sync, Stax eval suite, Market/Plugin auto-translation, Ubuntu TZ sync & OperitPlus branding

**Done**
- **Upstream sync (`main`)**: Merged `upstream/main` (`v1.12.2+2`, `7a39941b`) cleanly into fork `main` (`cfefea8d`), then cut fork feature branch `feat/operitplus-stax` and two clean `upstream/dev` PR worktrees (`OperitPlus-wt/fix-i18n-missing-en`, `OperitPlus-wt/feat-publish-auto-localize`).
- **Stax 2-Tier Localization Eval & Guardrails (`feat/operitplus-stax`)**:
  - Upgraded `scripts/dev/check_i18n.py` with printf/brace placeholder parity checks, leftover CJK checks in English strings/maps, `--strict`, and `--audit-kt` (1,195 Kotlin files scanned: 155 UI, 749 prompt, 2,044 log/internal CJK literals).
  - Built `tools/eval/` (`heuristics.py`, `rubrics.py`, `golden_dataset.jsonl` with 40 ZH→EN cases + 16 synthetic bad candidates, `run_eval.py`, `README.md`) implementing Stax's Apache-2.0 6-part anchored rubrics (`0.0–1.0`) and Side-by-Side (SxS) A/B benchmarking with latency/token/cost tracking.
- **Automated Market & Installed-Plugin Translation (`feat/operitplus-stax`)**:
  - Added `data/localization/` (`TranslationHeuristics.kt`, `MarketTranslationCache.kt`, `MarketLocalizationService.kt`) using `EnhancedAIService.acquireAIServiceForFunction(FunctionType.TRANSLATION)`, a persistent 500-entry SHA-256 LRU cache, Stax Tier-1 post-validation, and explicit states (`Original`, `Translating`, `Translated(showingOriginal)`, `Failed(reason)` — zero silent fallbacks, source plugins untouched).
  - Upgraded `FunctionalPrompts.kt` (`translationSystemPrompt/UserPrompt` + structured JSON `marketMetadataTranslation*`).
  - Wired opt-in "Auto-translate" chip + per-card/detail "Translated · Original" toggle into `UnifiedMarketScreen`, `UnifiedMarketDetailEntryScreen`, and `PackageDetailsDialog`.
- **Ubuntu PRoot Timezone Sync & Stax Model-Audit Package (`feat/operitplus-stax`, for `@BuddhaDiedLaughing` ShizukuPlus#628)**:
  - Added `TerminalTimezoneSync.kt` hooked into `Terminal.kt` (`initialize()`, `createSession()`, `destroy()`) to idempotently sync Android's validated `TimeZone.getDefault().id` into PRoot (`TZ`, `/etc/profile.d/operitplus-tz.sh` or `~/.bashrc`, `/etc/localtime`, `/etc/timezone`).
  - Added bundled `stax_model_audit.js` (also mirrored to `examples/stax_model_audit.js` + `tools/example_packages/packages_whitelist.txt`) with full `en`/`zh` `LocalizedText` and 3 tools: `check_response_heuristics`, `build_audit_rubric`, `build_sxs_comparison_prompt`.
- **OperitPlus Side-by-Side Identity, Branding & Fork CI (`feat/operitplus-stax`)**:
  - Set `applicationId = "com.ai.assistance.operit.plus"` (keeping `namespace = "com.ai.assistance.operit"`), `versionName = "1.12.2+2-p1"`, per-buildType `OperitPlus*` app names, and `shortcuts.xml` targetPackage overlays for `main`, `debug`, and `clone`.
  - Guarded rotation signing in `app/build.gradle.kts` on `APK_ROTATION_LINEAGE_FILE`, enabled `feat/*` builds in `.github/workflows/android-build.yml`, and added `.github/workflows/operitplus-i18n-eval.yml`.
- **Upstreamable PR worktrees (off `upstream/dev`)**:
  - `OperitPlus-wt/fix-i18n-missing-en`: fixed all 5 missing-`en` maps (`automatic_ui_subagent.js`/`.ts`, `context_limiter_c/manifest.json`), filled all 7 missing `values-en` keys (`100.0%` coverage), fixed `autoglm_status_success` placeholder mismatch, and extracted all 18 hardcoded Chinese UI strings in `ui/features/packages/`. (Synced the 5 missing-`en` maps, 7 missing `values-en` keys, and `autoglm_status_success` fix into `feat/operitplus-stax` as well.)
  - `OperitPlus-wt/feat-publish-auto-localize`: added `PublishMetadataLocalizationHelper.kt` + locale-aware `FunctionalPrompts.translation*` wired into both `RepoMarketPublishScreen` and `ArtifactPublishScreen`.

**Next**
- Push `feat/operitplus-stax` (once user approves) to run GitHub Actions (`android-build.yml` + `operitplus-i18n-eval.yml`) as the full Kotlin/NDK compile gate, then test side-by-side install alongside upstream Operit.
- Open upstream PRs against `AAswordman/Operit:dev` from `fix/i18n-missing-en` and `feat/publish-auto-localize` once user approves pushing.


## 2026-12-03: Fork-only consolidation on `main`
- Clarified workflow with user: OperitPlus pulls from upstream and keeps all PRs/issues inside `thejaustin/OperitPlus` (closed accidental upstream PRs `AAswordman/Operit#1535` and `#1536`).
- Cherry-picked all remaining i18n UI extractions (`fix/i18n-missing-en`) and the publish-time metadata translator (`feat/publish-auto-localize`) directly onto fork `main`, resolved `strings.xml` + `FunctionalPrompts.kt` overlaps cleanly, updated `CLAUDE.md` and `README.md`, and removed the temporary `OperitPlus-wt/*` worktrees.
