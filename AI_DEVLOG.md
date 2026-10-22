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
