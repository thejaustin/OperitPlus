<h1 align="center">
  <img src="app/src/main/assets/logo.svg" width="48" height="48" align="absmiddle" alt=""> OperitPlus
</h1>

<div align="center">
  <strong>Localization-first, quality-of-life fork of <a href="https://github.com/AAswordman/Operit">AAswordman/Operit</a></strong>
  <br>
  <a href="README.zh-CN.md">中文 (Upstream)</a> | <span>English</span>
  <br>
  <a href="https://github.com/thejaustin/OperitPlus"><img src="https://img.shields.io/github/last-commit/thejaustin/OperitPlus" alt="OperitPlus Last Commit"></a>
  <a href="https://github.com/thejaustin/OperitPlus/actions/workflows/android-build.yml"><img src="https://github.com/thejaustin/OperitPlus/actions/workflows/android-build.yml/badge.svg" alt="Android Build"></a>
  <a href="https://github.com/thejaustin/OperitPlus/actions/workflows/operitplus-i18n-eval.yml"><img src="https://github.com/thejaustin/OperitPlus/actions/workflows/operitplus-i18n-eval.yml/badge.svg" alt="OperitPlus i18n & Eval Gate"></a>
  <img src="https://img.shields.io/badge/Platform-Android_8.0%2B-brightgreen.svg" alt="Platform">
  <a href="https://github.com/AAswordman/Operit/releases/latest"><img src="https://img.shields.io/badge/Upstream-Operit_v1.12.2%2B2-blue.svg" alt="Upstream Base"></a>
  <br>
  <a href="https://operit.app/"><img src="https://img.shields.io/badge/📖-Upstream_User_Guide-blue.svg" alt="User Guide"></a>
  <a href="docs/doc-src/dev-core/CONTRIBUTING.md"><img src="https://img.shields.io/badge/contributions-welcome-brightgreen.svg" alt="Contributions Welcome"></a>
</div>

---

## ✨ What's Different in OperitPlus vs. Upstream Operit

**OperitPlus** tracks [AAswordman/Operit](https://github.com/AAswordman/Operit) closely (currently synced to upstream `v1.12.2+2`) with minimal divergence, focusing on **English-first localization**, **automated translation of the mostly Chinese marketplace/plugin ecosystem**, **deterministic + LLM-as-a-judge evaluation guardrails**, and **mobile quality-of-life fixes**. Upstream-friendly fixes are maintained on clean `upstream/dev` PR branches so improvements flow back upstream.

| Area | Upstream Operit | OperitPlus |
|------|-----------------|------------|
| **Package ID & Side-by-Side Install** | `com.ai.assistance.operit` (`Operit AI`) | `com.ai.assistance.operit.plus` (`OperitPlus` / `Debug` / `Clone` / `Nightly`) with matching `shortcuts.xml` overlays — installs cleanly alongside upstream Operit |
| **Marketplace & Plugin Translation** | Plain Chinese strings on most community `MarketV2Entry` listings; missing-locale `LocalizedText` falls back to Chinese | Opt-in **Auto-translate** toggle + explicit **"Translated · Show original"** controls across Market browse cards, detail pages, and installed package dialogs using `FunctionType.TRANSLATION`, a persistent 500-entry SHA-256 LRU cache, and deterministic post-validation (source plugin files untouched; zero silent fallbacks) |
| **Publish-Time Auto-Localization** | Manual metadata entry | Upstreamable one-tap **Translate metadata** helper (`feat/publish-auto-localize`) for `RepoMarketPublishScreen` and `ArtifactPublishScreen` with preview, undo, and placeholder-safe prompts |
| **English Coverage & Bundled Packages** | Occasional missing `values-en` keys, missing `en` plugin metadata maps, and hardcoded Chinese UI literals | **100.0% `values-en` coverage** (`7792/7792`), zero missing-`en` bundled package/manifest maps (`automatic_ui_subagent.js`, `examples/context_limiter_c/manifest.json`), `autoglm_status_success` placeholder fix, and extracted Package/Market UI strings (`fix/i18n-missing-en`) |
| **Translation & Prompt Evaluation** | Manual spot checks + `tools/string/` scripts | **Stax-inspired 2-tier eval & i18n gate**: upgraded `scripts/dev/check_i18n.py` (placeholder parity, CJK leakage, `--audit-kt` UI-vs-prompt classifier), `tools/eval/` (40-case golden ZH→EN dataset, zero-cost heuristics, 6-part anchored `0.0–1.0` autorater rubrics, Pairwise SxS A/B runner with latency/token/cost telemetry), and CI workflow `.github/workflows/operitplus-i18n-eval.yml` |
| **Ubuntu PRoot Clock / Timezone** | PRoot environment does not inherit Android's timezone (defaults to UTC / China time) | Automatic, idempotent **Ubuntu PRoot timezone sync** (`TerminalTimezoneSync`) propagating Android's validated `TimeZone.getDefault().id` into `TZ`, `/etc/profile.d/operitplus-tz.sh` (or `~/.bashrc`), `/etc/localtime`, and `/etc/timezone` on terminal init/session start |
| **Model Output Auditing / Second Opinion** | Manual re-prompting | Bundled bilingual **`stax_model_audit.js`** package with deterministic response heuristics (`check_response_heuristics`), anchored autorater prompts (`build_audit_rubric`), and Side-by-Side comparison prompts (`build_sxs_comparison_prompt`) to audit/sanity-check cheaper primary models (e.g., DeepSeek) |
| **Fork CI & Signing** | `assembleRelease` / `assembleNightly` require upstream's private V3 rotation lineage | Rotation signing guarded on `APK_ROTATION_LINEAGE_FILE`, `feat/*` Android builds enabled in `.github/workflows/android-build.yml`, plus fast i18n/eval CI gate |

---

## 🙏 Acknowledgments & Idea Origins

OperitPlus exists because of generous community feedback, real-world testing, and open-source inspiration:

- **[@BuddhaDiedLaughing](https://github.com/BuddhaDiedLaughing)** — Huge thank-you for sparking the idea for OperitPlus, championing how capable Operit is for global users, and sharing the concrete workflow pain points that shaped this fork:
  - First suggesting *"a polished Operit fork with better English localization"* in [thejaustin/ShizukuPlus#488 (comment)](https://github.com/thejaustin/ShizukuPlus/issues/488#issuecomment-5748472270) and pushing us to dive into Operit ([follow-up](https://github.com/thejaustin/ShizukuPlus/issues/488#issuecomment-5754963213)).
  - Detailing the **automated plugin/marketplace translation** need, **out-of-the-box Ubuntu PRoot clock/timezone localization**, **side-by-side migration**, and **sanity-checking / auditing cheaper models like DeepSeek** in [thejaustin/ShizukuPlus#628](https://github.com/thejaustin/ShizukuPlus/issues/628) ([wishlist & workflow notes](https://github.com/thejaustin/ShizukuPlus/issues/628#issuecomment-6397227903), [model auditing discussion](https://github.com/thejaustin/ShizukuPlus/issues/628#issuecomment-6405151147)).
  - Real-world Operit + Shizuku+ privileged daemon & testing feedback in [thejaustin/ShizukuPlus#531](https://github.com/thejaustin/ShizukuPlus/issues/531) and [thejaustin/ShizukuPlus#526](https://github.com/thejaustin/ShizukuPlus/issues/526).
- **[Google Labs — Stax (`google-labs-code/stax`)](https://github.com/google-labs-code/stax)** *(Apache-2.0)* — Inspiration for the 2-tier deterministic-heuristic + LLM-as-a-judge evaluation pattern, discrete anchored 6-part autorater rubrics (`0.0 / 0.25 / 0.5 / 0.75 / 1.0`), and Side-by-Side (SxS) A/B benchmarking adapted in `tools/eval/`, `TranslationHeuristics.kt`, and `stax_model_audit.js`.
- **[@AAswordman](https://github.com/AAswordman) & the [Operit Contributors](https://github.com/AAswordman/Operit/graphs/contributors)** — Creators of upstream **Operit AI**. Everything below describes the upstream Operit platform that OperitPlus builds on.

---

<h2 align="center">Upstream Operit AI Overview</h2>

<div align="center">
  <a href="https://trendshift.io/repositories/14027?utm_source=repository-badge&utm_medium=badge&utm_campaign=badge-repository-14027" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/repositories/14027" alt="AAswordman/Operit | Trendshift" width="250" height="55"/></a>
  <a href="https://trendshift.io/repositories/14027?utm_source=trendshift-badge&utm_medium=badge&utm_campaign=badge-trendshift-14027" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/14027/daily?language=Kotlin" alt="AAswordman/Operit | Trendshift Daily #1 (Kotlin)" width="250" height="55"/></a>
  <a href="https://trendshift.io/repositories/14027?utm_source=trendshift-badge&utm_medium=badge&utm_campaign=badge-trendshift-14027" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/14027/daily" alt="AAswordman/Operit | Trendshift Daily #2 (All Languages)" width="250" height="55"/></a>
  <a href="https://trendshift.io/repositories/14027?utm_source=trendshift-badge&utm_medium=badge&utm_campaign=badge-trendshift-14027" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/14027/weekly?language=Kotlin" alt="AAswordman/Operit | Trendshift Weekly #1 (Kotlin)" width="250" height="55"/></a>
  <a href="https://trendshift.io/repositories/14027?utm_source=trendshift-badge&utm_medium=badge&utm_campaign=badge-trendshift-14027" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/14027/monthly?language=Kotlin" alt="AAswordman/Operit | Trendshift" width="250" height="55"/></a>
</div>

<div align="center">
  <img src="docs/assets/readme/operit-ai-banner-en.webp" width="100%" alt="Operit AI - Android's most powerful, most feature-complete, and longest-running open-source AI Agent">
</div>

## 🚀 Operit 2: Operit's Cross-Platform Successor

This repository is Operit's Android edition. Operit 2 is a separate second-generation implementation centered on a shared Rust runtime, Flutter clients, and the `operit2` CLI/TUI. It currently includes implementation or build paths for Android, iOS, Windows, macOS, Linux, and Web, with OpenHarmony support under active development. To follow the cross-platform version, visit [Operit 2](https://github.com/AAswordman/Operit2).

<a href="https://github.com/AAswordman/Operit2">
  <img src="docs/assets/readme/operit2-matrix-cards-en.png" width="100%" alt="Operit 2 cross-platform open-source AI Agent">
</a>

## Introduction

**Operit AI** is an open-source AI Agent platform for Android that supports cloud and local models, connecting them to Android system capabilities, terminals, browsers, files, and project workspaces to perform real tasks such as information retrieval, file processing, code development, and device automation through tool calling, workflows, and extensions such as ToolPkg, MCP, and Skills.

## Highlights

- **A task-oriented agent workspace**: Work with attachments, workspace context, tool execution progress, file changes, and multi-turn tasks
- **Your choice of models and services**: Connect cloud models, custom compatible endpoints, and key pools, or use MNN models and GGUF models through llama.cpp
- **Deep Android and web integration**: Use system capabilities after authorization, operate app interfaces, and read or interact with pages through the built-in browser
- **Mobile development and terminal environment**: Manage projects, edit code, preview web apps, and use an Ubuntu 24.04 user space, SSH, and SFTP on your phone
- **Long-term memory and characters**: Manage graph-based memory, chat history, character cards, and multi-character conversations, with an independent set of capabilities assigned to each character
- **Composable extensions and automation**: Combine tools through the unified marketplace, workflows, and system integrations to create repeatable task flows

## Feature Showcase

<a href="docs/assets/readme/operit-agent-task-flow-2400x1000-v3-en.png">
  <img src="docs/assets/readme/operit-agent-task-flow-2400x1000-v3-en.png" width="100%" alt="Agent task execution: from request input and tool execution to live preview, debugging, and delivery">
</a>

<a href="docs/assets/readme/operit-android-automation-2400x1000-v2-en.png">
  <img src="docs/assets/readme/operit-android-automation-2400x1000-v2-en.png" width="100%" alt="Android automation demo">
</a>

<a href="docs/assets/readme/operit-memory-multicharacter-chat-2400x1000-v2-en.png">
  <img src="docs/assets/readme/operit-memory-multicharacter-chat-2400x1000-v2-en.png" width="100%" alt="Memory and multi-character chat demo">
</a>

<a href="docs/assets/readme/operit-workspace-ubuntu-workflow-2400x1000-en.png">
  <img src="docs/assets/readme/operit-workspace-ubuntu-workflow-2400x1000-en.png" width="100%" alt="Workspace and Ubuntu workflow demo">
</a>

<a href="docs/assets/readme/operit-plugin-ecosystem-agent-creation-2400x1000-v3-en.png">
  <img src="docs/assets/readme/operit-plugin-ecosystem-agent-creation-2400x1000-v3-en.png" width="100%" alt="Plugin ecosystem and agent creation demo">
</a>

## Main Features

<details>
<summary><b>AI Chat and Models</b></summary>

- Add images, audio, video, documents, and workspace files to conversation context
- Use message branches, chat-history grouping and migration, automatic summaries, context limits, and parallel conversations
- Connect OpenAI Chat/Responses, Anthropic, Gemini, and many compatible services, with additional providers available through ToolPkg
- Manage multiple model configurations, parameters, key pools, and connection tests
- Assign separate models to chat, memory, summarization, UI control, and other tasks
- Run local inference with built-in MNN support or run GGUF models with llama.cpp
- Connect to local model services such as Ollama and LM Studio

</details>

<details>
<summary><b>Tools, Device Automation, and Browser Agent</b></summary>

- Use built-in tools for files, networking, search, media, system operations, software management, and development
- Choose among Allow automatically, Ask every time, and Deny for each tool; the default setting asks for permission
- Automate Android interfaces through Accessibility, ADB-level debugging access provided by Shizuku, or Root
- Use PhoneAgent/AutoGLM with visual screen understanding to perform actions; capabilities such as virtual displays require the appropriate permissions and device support
- Use the built-in browser with tabs, history, bookmarks, downloads, permissions, multiple windows, and user scripts
- Let the browser agent inspect page structure, click elements, enter text, scroll, send key presses, and capture screenshots
- Use OCR, image understanding, the camera, FFmpeg, web access, and file transfer tools

</details>

<details>
<summary><b>Project Workspaces and Terminal</b></summary>

- Start from Web, Android, Flutter, Node.js, TypeScript, Python, Java, Go, and other project templates
- Use a file tree, code editor, syntax highlighting, live previews, change tracking, backups, and export tools
- Bind a workspace to a chat so the AI can read project rules, reference files, and modify code
- Access app-internal directories, SAF, SFTP, and SSH file systems as workspaces
- Run an Ubuntu 24.04 ARM64 user space through PRoot by default, with chroot available on supported setups
- Use multiple terminal sessions, Python, Node.js, vim, SSH, tmux, custom keys, and custom package sources
- Work with development tools including Logcat, SQLite, Git, APKTool, and HTML packaging

</details>

<details>
<summary><b>Memory, Characters, and Chat Management</b></summary>

- Manage multiple memory spaces, imported and chunked documents, editable node relationships, and hybrid search
- Extract information from conversations and attachments, then use temporal, semantic, and relational retrieval for long-term memory
- Import, export, back up, and share character cards by QR code, including Tavern JSON/PNG formats
- Bind separate models, memory spaces, tool packages, Skills, and MCP services to each character
- Run multi-character group chats with mentions, separate histories, and collaboration between characters
- Import, export, lock, branch, migrate in bulk, back up, and restore chat records

</details>

<details>
<summary><b>Extension Marketplace and Workflows</b></summary>

- Search, install, and manage scripts, ToolPkg, Skills, and MCP services through one unified marketplace
- Use the separate prompt and tag marketplace, along with project and Artifact management and publishing flows
- Extend tools, interfaces, model providers, hooks, and runtime behavior through ToolPkg
- Run local or remote MCP services, including launch methods such as uvx and npx
- Build visual workflows from trigger, execution, condition, logic, and data extraction nodes
- Trigger workflows manually, on schedules, through Tasker, intents, voice, or app startup
- Inspect workflow logs and statistics, cancel runs, and manage workflows in batches

</details>

<details>
<summary><b>Voice, Avatars, and Interface</b></summary>

- Use local Chinese and English speech recognition or cloud STT interfaces such as OpenAI and Deepgram
- Use Android system TTS, local ONNX VITS, custom HTTP services, and multiple cloud TTS providers
- Enable continuous voice conversations, background wake-up, custom wake templates, automatic read-aloud, and music queues
- Open Operit from a floating window, chat bubble, home-screen widget, or the Android default assistant entry point
- Use virtual avatars in DragonBones, WebP, MP4, MMD, glTF/GLB, and FBX formats
- Customize themes, fonts, chat bubbles, backgrounds, toolbars, Markdown rendering, and layouts
- Choose Chinese, English, Korean, Spanish, Malay, Indonesian, Brazilian Portuguese, or Romanian, or follow the system language
- Optionally enable the LAN Web Chat and HTTP API, which are disabled by default; configure a bearer token and assess the risks of LAN exposure before enabling them

</details>

## Quick Start

| Item | Description |
|------|-------------|
| **System Requirements** | Android 8.0 (API 26) or newer; ARM64 (`arm64-v8a`) devices only |
| **Resource Usage** | Memory and storage usage depend on the terminal environment, installed tool packages, and local models; reserve space according to each model's documentation |
| **Download** | Get the latest APK from the [Releases page](https://github.com/AAswordman/Operit/releases) |
| **User Guide** | Visit the [Operit website](https://operit.app/) for tutorials and examples |

> **Security notice:** Only download installation packages from the official [Releases page](https://github.com/AAswordman/Operit/releases) or the [Operit website](https://operit.app/). Packages from unknown sources may be modified and may put your data or device at risk.

Installation: Download the APK → Install and launch → Follow the setup flow to configure models and permissions → Start using Operit

> **Data and network boundaries:** Chats, characters, memories, and model configurations are stored locally by the app. Cloud-model requests are sent from your device to the provider endpoint you configure; Operit does not host chat inference. Marketplace, MCP, Skill, speech, and drawing features may connect to third-party services. Web Chat/HTTP API are disabled by default; review network exposure and bearer-token settings before enabling them, and use Android intent/broadcast integrations only with trusted apps.

## Project Evolution

- **April to August 2025 · From AI chat to tool execution**: Added tool calling, MCP, voice, floating windows, web development, and character cards
- **September to December 2025 · Deeper device and development integration**: Added the Ubuntu terminal, memory system, MNN, SSH workspaces, GUI automation, and the Skill ecosystem
- **2026 to present · A mobile agent platform**: Expanded workflows, GGUF local inference, the browser agent, character group chat, Web Chat, ToolPkg, and the unified marketplace

<details>
<summary><b>View selected release summaries</b></summary>

- **v1.12.0 · 2026-07-01**: Introduced a unified marketplace and Artifact workflows, enhanced project workspaces and the ToolPkg runtime, expanded language, voice, and media support, and improved crash recovery
- **v1.11.0 · 2026-05-16**: Added Web Chat, the Artifact marketplace, ToolPkg AI providers and hooks, and improvements to memory, context, and browser automation
- **v1.10.1 · 2026-04-17**: Upgraded the built-in browser and web automation, added FBX avatars, liquid-glass themes, and a local HTTP chat entry point
- **v1.10.0 · 2026-03-18**: Added character group chat, AI self-configuration, Ollama/NVIDIA/OpenAI Responses modes, and more development tools
- **v1.9.1 · 2026-02-20**: Focused fixes for terminals, strict tool calling, remote MCP, memory, and workflows
- **v1.9.0 · 2026-02-17**: Added mobile web automation, Windows terminal control, the SQLite viewer, and Android workspace templates
- **v1.8.1 · 2026-02-03**: Added llama.cpp GGUF local inference and expanded interface, backup, Skill, and workspace capabilities
- **v1.8.0 · 2026-01-13**: Introduced workflows, voice wake triggers, parallel conversations, and automatic backups
- **v1.7.1 · 2025-12-31**: Added Root virtual displays, the Skill protocol and marketplace, region-based screen recognition, and chat locking
- **v1.7.0 · 2025-12-19**: Introduced AutoGLM GUI automation and virtual displays
- **v1.6.4 · 2025-12-12**: Integrated AutoGLM and improved automation status indicators, tool-package environment variables, and debug logs
- **v1.6.3 · 2025-12-07**: Added native tool calling, multi-model configurations, SSH file systems, and workspace project templates
- **v1.6.2 · 2025-11-22**: Expanded chat branching and migration, context binding, and academic search
- **v1.6.1 · 2025-11-16**: Refactored UI rendering and added visual understanding, SSH terminals, automatic summaries, and Deep Search
- **v1.6.0 · 2025-10-21**: Added MNN local models, intelligent memory, Tasker integration, and desktop pets
- **v1.5.2 · 2025-10-05**: Improved MCP, workspace `.gitignore` support, camera tools, HTML rendering, and regex filters
- **v1.5.1 · 2025-09-25**: Added the MCP marketplace, key pools, workspace rollback on chat resend, and manual memory refresh
- **v1.5.0 · 2025-09-20**: Integrated the Ubuntu 24.04 terminal and Deep Search mode
- **v1.4.0 · 2025-09-01**: Added parallel tool execution, the character card system, and PNG character card import
- **v1.3.0 · 2025-08-04**: Added web development, the theme selector, and Anthropic Claude support
- **v1.2.x · 2025-07**: Added voice conversations, the knowledge base, and DragonBones animation
- **v1.1.x · 2025-05 to 06**: Added MCP, OCR, floating windows, and Gemini support
- **v1.0.0 · 2025-04-11**: Released basic AI chat, tool calling, and Shizuku/Root integration

</details>

See the [Releases page](https://github.com/AAswordman/Operit/releases) for complete release notes.

## Open Source and Collaboration

Contributions to Operit's scripts, extensions, documentation, and core features are welcome.

- [Contribution Guide](docs/doc-src/dev-core/CONTRIBUTING.md)
- [Build Guide](docs/doc-src/dev-core/BUILDING.md)
- [Script Development Guide (Chinese)](docs/SCRIPT_DEV_GUIDE.md)
- [ToolPkg Format Guide (Chinese)](docs/TOOLPKG_FORMAT_GUIDE.md)
- Building requires the external `subpack.zip`, `jniLibs.zip`, and `libs.zip` archives and an initialized `terminal` submodule; the default local STT model is fetched and verified according to `app/config/stt-model-assets.properties`
- Community: [QQ Group](https://qm.qq.com/q/Sa4fKEH7sO) | [Discord](https://discord.gg/YnV9MWurRF)

### Contributors

<a href="https://github.com/AAswordman/Operit/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=AAswordman/Operit" alt="Operit Contributors">
</a>

## Support Development

If Operit is useful to you, you can voluntarily support ongoing development and basic project operations:

- International support: [Patreon](https://www.patreon.com/c/aaswordsman)
- Mainland China: [Afdian](https://afdian.com/a/aaswordsman)
- Support is entirely voluntary and does not unlock features, quotas, updates, answers to questions, or other benefits
- Choosing not to support does not affect normal use, updates, or access to the source code

## License

The main code in this repository is licensed under [GNU LGPL v3 (LGPL-3.0-only)](https://spdx.org/licenses/LGPL-3.0-only.html). Tools, examples, templates, and third-party dependencies may use other licenses; refer to [LICENSE](LICENSE), the license files in their respective directories, and package metadata for their terms.

## Star History

<div align="center">
  <a href="https://www.star-history.com/?repos=AAswordman%2FOperit&amp;type=date&amp;legend=top-left">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=AAswordman/Operit&amp;type=date&amp;theme=dark&amp;legend=top-left&amp;sealed_token=x2g4HD_vqrg9vWOmPW-1NFSSSJK2LImmWpVQBambbxIE2pHqGHAzid1rnimOClPo9Xjg6oLM4771kAIr_JgdboIOqdJuFVSozXRgW2w2HOOSCBtWbL1w9w">
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=AAswordman%2FOperit&amp;type=date&amp;legend=top-left&amp;sealed_token=x2g4HD_vqrg9vWOmPW-1NFSSSJK2LImmWpVQBambbxIE2pHqGHAzid1rnimOClPo9Xjg6oLM4771kAIr_JgdboIOqdJuFVSozXRgW2w2HOOSCBtWbL1w9w">
      <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=AAswordman%2FOperit&amp;type=date&amp;legend=top-left&amp;sealed_token=x2g4HD_vqrg9vWOmPW-1NFSSSJK2LImmWpVQBambbxIE2pHqGHAzid1rnimOClPo9Xjg6oLM4771kAIr_JgdboIOqdJuFVSozXRgW2w2HOOSCBtWbL1w9w">
    </picture>
  </a>
</div>

---

<div align="center">
  <sub>Made with ❤️ by the Operit Team</sub>
</div>