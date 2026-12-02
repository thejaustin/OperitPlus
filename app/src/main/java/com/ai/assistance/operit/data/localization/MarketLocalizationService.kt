package com.ai.assistance.operit.data.localization

import android.content.Context
import com.ai.assistance.operit.R
import com.ai.assistance.operit.api.chat.EnhancedAIService
import com.ai.assistance.operit.core.chat.hooks.PromptTurn
import com.ai.assistance.operit.core.chat.hooks.PromptTurnKind
import com.ai.assistance.operit.core.config.FunctionalPrompts
import com.ai.assistance.operit.core.tools.LocalizedText
import com.ai.assistance.operit.core.tools.PackageTool
import com.ai.assistance.operit.core.tools.ToolPackage
import com.ai.assistance.operit.data.api.MarketV2Entry
import com.ai.assistance.operit.data.model.ApiProviderType
import com.ai.assistance.operit.data.model.FunctionType
import com.ai.assistance.operit.data.model.ModelConfigData
import com.ai.assistance.operit.util.AppLogger
import com.ai.assistance.operit.util.LocaleUtils
import java.util.Locale
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put

@Serializable
data class TranslatedMarketMetadata(
    val title: String,
    val description: String,
    val detail: String
)

sealed interface MarketTranslationState {
    data object Original : MarketTranslationState
    data object Translating : MarketTranslationState
    data class Translated(
        val metadata: TranslatedMarketMetadata,
        val showingOriginal: Boolean = false,
        val targetLanguageCode: String = ""
    ) : MarketTranslationState
    data class Failed(
        val reason: String
    ) : MarketTranslationState
}

@Serializable
data class TranslatedPackageMetadata(
    val displayName: String,
    val description: String,
    val toolDescriptions: Map<String, String> = emptyMap()
)

sealed interface PackageTranslationState {
    data object Original : PackageTranslationState
    data object Translating : PackageTranslationState
    data class Translated(
        val metadata: TranslatedPackageMetadata,
        val showingOriginal: Boolean = false,
        val targetLanguageCode: String = ""
    ) : PackageTranslationState
    data class Failed(
        val reason: String
    ) : PackageTranslationState
}

/**
 * Singleton localization service that overlays LLM translations on MarketV2 entries
 * and installed ToolPackage metadata using [FunctionType.TRANSLATION], backed by
 * [MarketTranslationCache] and Stax Tier-1 [TranslationHeuristics] validation.
 *
 * Installed plugin source files are never mutated.
 */
class MarketLocalizationService private constructor(context: Context) {

    private val appContext = context.applicationContext
    private val cache = MarketTranslationCache.getInstance(appContext)
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    private val _autoTranslateEnabled = MutableStateFlow(cache.isAutoTranslateMarketEnabled())
    val autoTranslateEnabled: StateFlow<Boolean> = _autoTranslateEnabled.asStateFlow()

    private val _marketTranslations =
        MutableStateFlow<Map<String, MarketTranslationState>>(emptyMap())
    val marketTranslations: StateFlow<Map<String, MarketTranslationState>> =
        _marketTranslations.asStateFlow()

    private val _packageTranslations =
        MutableStateFlow<Map<String, PackageTranslationState>>(emptyMap())
    val packageTranslations: StateFlow<Map<String, PackageTranslationState>> =
        _packageTranslations.asStateFlow()

    private val inFlightMutex = Mutex()
    private val inFlightMarketIds = mutableSetOf<String>()
    private val inFlightPackageKeys = mutableSetOf<String>()
    private val translationSemaphore = Semaphore(MAX_CONCURRENT_TRANSLATIONS)

    fun currentLanguageCode(): String {
        return LocaleUtils.getCurrentLanguage(appContext)
    }

    fun isNonChineseLocale(): Boolean {
        return !LocaleUtils.usesChineseContent(appContext)
    }

    fun resolveTargetLanguageDisplayName(languageCode: String): String {
        return when (languageCode) {
            LocaleUtils.LanguageCodes.CHINESE -> "Chinese"
            LocaleUtils.LanguageCodes.ENGLISH -> "English"
            LocaleUtils.LanguageCodes.JAPANESE -> "Japanese"
            LocaleUtils.LanguageCodes.KOREAN -> "Korean"
            LocaleUtils.LanguageCodes.SPANISH -> "Spanish"
            LocaleUtils.LanguageCodes.MALAY -> "Malay"
            LocaleUtils.LanguageCodes.INDONESIAN -> "Indonesian"
            LocaleUtils.LanguageCodes.PORTUGUESE_BRAZIL -> "Portuguese (Brazil)"
            LocaleUtils.LanguageCodes.ROMANIAN -> "Romanian"
            else -> Locale.forLanguageTag(languageCode)
                .getDisplayName(Locale.ENGLISH)
                .takeIf { it.isNotBlank() }
                ?: languageCode
        }
    }

    fun setAutoTranslateEnabled(enabled: Boolean) {
        cache.setAutoTranslateMarketEnabled(enabled)
        _autoTranslateEnabled.value = enabled
    }

    fun needsTranslation(entry: MarketV2Entry): Boolean {
        if (!isNonChineseLocale()) {
            return false
        }
        return TranslationHeuristics.containsCjk(entry.title) ||
            TranslationHeuristics.containsCjk(entry.description) ||
            TranslationHeuristics.containsCjk(entry.detail)
    }

    fun needsPackageTranslation(
        resolveContext: Context,
        toolPackage: ToolPackage?,
        resolvedDisplayName: String,
        resolvedDescription: String,
        tools: List<PackageTool>
    ): Boolean {
        if (!isNonChineseLocale()) {
            return false
        }
        val currentLang = currentLanguageCode()

        if (toolPackage != null) {
            val displayLacksLocale = !toolPackage.displayName.hasExplicitLocaleMatch(currentLang)
            if (displayLacksLocale && TranslationHeuristics.containsCjk(resolvedDisplayName)) {
                return true
            }
            val descLacksLocale = !toolPackage.description.hasExplicitLocaleMatch(currentLang)
            if (descLacksLocale && TranslationHeuristics.containsCjk(resolvedDescription)) {
                return true
            }
            for (tool in tools) {
                val resolvedToolDesc = tool.description.resolve(resolveContext)
                if (!tool.description.hasExplicitLocaleMatch(currentLang) &&
                    TranslationHeuristics.containsCjk(resolvedToolDesc)
                ) {
                    return true
                }
            }
        }

        return TranslationHeuristics.containsCjk(resolvedDisplayName) ||
            TranslationHeuristics.containsCjk(resolvedDescription) ||
            tools.any { TranslationHeuristics.containsCjk(it.description.resolve(resolveContext)) }
    }

    fun toggleMarketOriginal(entryId: String) {
        val key = entryId.trim()
        if (key.isBlank()) return
        _marketTranslations.update { current ->
            val state = current[key] as? MarketTranslationState.Translated ?: return@update current
            current + (key to state.copy(showingOriginal = !state.showingOriginal))
        }
    }

    fun togglePackageOriginal(packageKey: String) {
        val key = packageKey.trim()
        if (key.isBlank()) return
        _packageTranslations.update { current ->
            val state = current[key] as? PackageTranslationState.Translated ?: return@update current
            current + (key to state.copy(showingOriginal = !state.showingOriginal))
        }
    }

    suspend fun hydrateMarketEntriesFromCache(entries: List<MarketV2Entry>) {
        if (entries.isEmpty()) return
        val targetLangCode = currentLanguageCode()
        val hydrated = mutableMapOf<String, MarketTranslationState>()

        for (entry in entries) {
            val entryId = entry.id.trim()
            if (entryId.isBlank()) continue
            val existing = _marketTranslations.value[entryId]
            if (existing is MarketTranslationState.Translated && existing.targetLanguageCode == targetLangCode) {
                continue
            }
            if (existing is MarketTranslationState.Translating) {
                continue
            }

            val source = TranslatedMarketMetadata(
                title = entry.title,
                description = entry.description,
                detail = entry.detail
            )
            val sourceJson = encodeMarketPayload(source)
            val cacheKey = cache.computeCacheKey(MARKET_PROMPT_VERSION, targetLangCode, sourceJson)
            val cachedJson = cache.get(cacheKey) ?: continue
            val decoded = runCatching {
                json.decodeFromString<TranslatedMarketMetadata>(cachedJson)
            }.getOrNull() ?: continue

            val validation = validateMarketMetadata(source, decoded, targetLangCode)
            if (validation.isValid) {
                hydrated[entryId] = MarketTranslationState.Translated(
                    metadata = decoded,
                    showingOriginal = false,
                    targetLanguageCode = targetLangCode
                )
            } else {
                cache.remove(cacheKey)
            }
        }

        if (hydrated.isNotEmpty()) {
            _marketTranslations.update { current ->
                current + hydrated.filterKeys { key ->
                    current[key] !is MarketTranslationState.Translating
                }
            }
        }
    }

    suspend fun translateMarketEntry(
        entry: MarketV2Entry,
        forceRefresh: Boolean = false
    ): MarketTranslationState {
        val entryId = entry.id.trim()
        if (entryId.isBlank()) {
            return MarketTranslationState.Failed("Missing market entry ID")
        }

        val source = TranslatedMarketMetadata(
            title = entry.title,
            description = entry.description,
            detail = entry.detail
        )
        if (source.title.isBlank() && source.description.isBlank() && source.detail.isBlank()) {
            return MarketTranslationState.Original
        }

        val targetLangCode = currentLanguageCode()
        val targetLangName = resolveTargetLanguageDisplayName(targetLangCode)
        val sourceJson = encodeMarketPayload(source)
        val cacheKey = cache.computeCacheKey(MARKET_PROMPT_VERSION, targetLangCode, sourceJson)

        if (!forceRefresh) {
            val cachedJson = cache.get(cacheKey)
            if (cachedJson != null) {
                val decoded = runCatching {
                    json.decodeFromString<TranslatedMarketMetadata>(cachedJson)
                }.getOrNull()
                if (decoded != null && validateMarketMetadata(source, decoded, targetLangCode).isValid) {
                    val state = MarketTranslationState.Translated(
                        metadata = decoded,
                        showingOriginal = false,
                        targetLanguageCode = targetLangCode
                    )
                    _marketTranslations.update { it + (entryId to state) }
                    return state
                } else {
                    cache.remove(cacheKey)
                }
            }
        }

        val acquired = inFlightMutex.withLock {
            if (entryId in inFlightMarketIds) {
                false
            } else {
                inFlightMarketIds.add(entryId)
                true
            }
        }
        if (!acquired) {
            return _marketTranslations.value[entryId] ?: MarketTranslationState.Translating
        }

        val previousState = _marketTranslations.value[entryId] ?: MarketTranslationState.Original
        _marketTranslations.update { it + (entryId to MarketTranslationState.Translating) }

        return try {
            translationSemaphore.withPermit {
                withContext(Dispatchers.IO) {
                    val rawOutput = requestStructuredTranslation(
                        targetLanguageName = targetLangName,
                        sourceJson = sourceJson
                    )
                    val parsed = parseMarketTranslationJson(rawOutput, source)
                    val validation = validateMarketMetadata(source, parsed, targetLangCode)
                    if (!validation.isValid) {
                        val localizedContext = LocaleUtils.getLocalizedContext(appContext)
                        val reason = localizedContext.getString(
                            R.string.market_translate_error_validation_failed,
                            validation.summary
                        )
                        val failedState = MarketTranslationState.Failed(reason)
                        _marketTranslations.update { it + (entryId to failedState) }
                        return@withContext failedState
                    }

                    cache.put(cacheKey, json.encodeToString(parsed))
                    val translatedState = MarketTranslationState.Translated(
                        metadata = parsed,
                        showingOriginal = false,
                        targetLanguageCode = targetLangCode
                    )
                    _marketTranslations.update { it + (entryId to translatedState) }
                    translatedState
                }
            }
        } catch (ce: CancellationException) {
            withContext(NonCancellable) {
                _marketTranslations.update { it + (entryId to previousState) }
            }
            throw ce
        } catch (e: Exception) {
            AppLogger.e(TAG, "Failed to translate market entry $entryId", e)
            val failedState = MarketTranslationState.Failed(formatFailureReason(e))
            _marketTranslations.update { it + (entryId to failedState) }
            failedState
        } finally {
            withContext(NonCancellable) {
                inFlightMutex.withLock {
                    inFlightMarketIds.remove(entryId)
                }
            }
        }
    }

    suspend fun hydratePackageFromCache(
        packageName: String,
        displayName: String,
        description: String,
        toolDescriptions: Map<String, String>
    ) {
        val key = packageName.trim()
        if (key.isBlank()) return
        val targetLangCode = currentLanguageCode()
        val existing = _packageTranslations.value[key]
        if (existing is PackageTranslationState.Translated && existing.targetLanguageCode == targetLangCode) {
            return
        }
        if (existing is PackageTranslationState.Translating) {
            return
        }

        val source = TranslatedPackageMetadata(
            displayName = displayName,
            description = description,
            toolDescriptions = toolDescriptions
        )
        val sourceJson = encodePackagePayload(source)
        val cacheKey = cache.computeCacheKey(PACKAGE_PROMPT_VERSION, targetLangCode, sourceJson)
        val cachedJson = cache.get(cacheKey) ?: return
        val decoded = runCatching {
            json.decodeFromString<TranslatedPackageMetadata>(cachedJson)
        }.getOrNull() ?: return

        if (validatePackageMetadata(source, decoded, targetLangCode).isValid) {
            _packageTranslations.update { current ->
                if (current[key] is PackageTranslationState.Translating) {
                    current
                } else {
                    current + (
                        key to PackageTranslationState.Translated(
                            metadata = decoded,
                            showingOriginal = false,
                            targetLanguageCode = targetLangCode
                        )
                    )
                }
            }
        } else {
            cache.remove(cacheKey)
        }
    }

    suspend fun translatePackageMetadata(
        packageName: String,
        displayName: String,
        description: String,
        toolDescriptions: Map<String, String>,
        forceRefresh: Boolean = false
    ): PackageTranslationState {
        val key = packageName.trim()
        if (key.isBlank()) {
            return PackageTranslationState.Failed("Missing package name")
        }

        val source = TranslatedPackageMetadata(
            displayName = displayName,
            description = description,
            toolDescriptions = toolDescriptions
        )
        if (source.displayName.isBlank() &&
            source.description.isBlank() &&
            source.toolDescriptions.values.all { it.isBlank() }
        ) {
            return PackageTranslationState.Original
        }

        val targetLangCode = currentLanguageCode()
        val targetLangName = resolveTargetLanguageDisplayName(targetLangCode)
        val sourceJson = encodePackagePayload(source)
        val cacheKey = cache.computeCacheKey(PACKAGE_PROMPT_VERSION, targetLangCode, sourceJson)

        if (!forceRefresh) {
            val cachedJson = cache.get(cacheKey)
            if (cachedJson != null) {
                val decoded = runCatching {
                    json.decodeFromString<TranslatedPackageMetadata>(cachedJson)
                }.getOrNull()
                if (decoded != null && validatePackageMetadata(source, decoded, targetLangCode).isValid) {
                    val state = PackageTranslationState.Translated(
                        metadata = decoded,
                        showingOriginal = false,
                        targetLanguageCode = targetLangCode
                    )
                    _packageTranslations.update { it + (key to state) }
                    return state
                } else {
                    cache.remove(cacheKey)
                }
            }
        }

        val acquired = inFlightMutex.withLock {
            if (key in inFlightPackageKeys) {
                false
            } else {
                inFlightPackageKeys.add(key)
                true
            }
        }
        if (!acquired) {
            return _packageTranslations.value[key] ?: PackageTranslationState.Translating
        }

        val previousState = _packageTranslations.value[key] ?: PackageTranslationState.Original
        _packageTranslations.update { it + (key to PackageTranslationState.Translating) }

        return try {
            translationSemaphore.withPermit {
                withContext(Dispatchers.IO) {
                    val rawOutput = requestStructuredTranslation(
                        targetLanguageName = targetLangName,
                        sourceJson = sourceJson
                    )
                    val parsed = parsePackageTranslationJson(rawOutput, source)
                    val validation = validatePackageMetadata(source, parsed, targetLangCode)
                    if (!validation.isValid) {
                        val localizedContext = LocaleUtils.getLocalizedContext(appContext)
                        val reason = localizedContext.getString(
                            R.string.market_translate_error_validation_failed,
                            validation.summary
                        )
                        val failedState = PackageTranslationState.Failed(reason)
                        _packageTranslations.update { it + (key to failedState) }
                        return@withContext failedState
                    }

                    cache.put(cacheKey, json.encodeToString(parsed))
                    val translatedState = PackageTranslationState.Translated(
                        metadata = parsed,
                        showingOriginal = false,
                        targetLanguageCode = targetLangCode
                    )
                    _packageTranslations.update { it + (key to translatedState) }
                    translatedState
                }
            }
        } catch (ce: CancellationException) {
            withContext(NonCancellable) {
                _packageTranslations.update { it + (key to previousState) }
            }
            throw ce
        } catch (e: Exception) {
            AppLogger.e(TAG, "Failed to translate package metadata for $key", e)
            val failedState = PackageTranslationState.Failed(formatFailureReason(e))
            _packageTranslations.update { it + (key to failedState) }
            failedState
        } finally {
            withContext(NonCancellable) {
                inFlightMutex.withLock {
                    inFlightPackageKeys.remove(key)
                }
            }
        }
    }

    private suspend fun requestStructuredTranslation(
        targetLanguageName: String,
        sourceJson: String
    ): String {
        val lease = EnhancedAIService.acquireAIServiceForFunction(appContext, FunctionType.TRANSLATION)
        try {
            ensureConfigReadyForTranslation(lease.modelConfig)
            val chatHistory = listOf(
                PromptTurn(
                    kind = PromptTurnKind.SYSTEM,
                    content = FunctionalPrompts.marketMetadataTranslationSystemPrompt()
                ),
                PromptTurn(
                    kind = PromptTurnKind.USER,
                    content = FunctionalPrompts.marketMetadataTranslationUserPrompt(
                        targetLanguage = targetLanguageName,
                        jsonPayload = sourceJson
                    )
                )
            )

            val contentBuilder = StringBuilder()
            val stream = lease.service.sendMessage(
                context = appContext,
                chatHistory = chatHistory,
                modelParameters = lease.modelParameters,
                enableThinking = false,
                stream = true,
                recordTokenUsage = true
            )
            stream.collect { chunk ->
                contentBuilder.append(chunk)
            }
            return contentBuilder.toString().trim()
        } finally {
            lease.close()
        }
    }

    private fun ensureConfigReadyForTranslation(config: ModelConfigData) {
        if (config.apiProviderType in PROVIDERS_WITHOUT_REQUIRED_API_KEY) {
            return
        }
        val hasApiKey =
            if (config.useMultipleApiKeys) {
                config.apiKeyPool.any { it.isEnabled && it.key.isNotBlank() }
            } else {
                config.apiKey.isNotBlank()
            }
        if (!hasApiKey) {
            val localizedContext = LocaleUtils.getLocalizedContext(appContext)
            throw IllegalStateException(
                localizedContext.getString(R.string.market_translate_error_no_api_key)
            )
        }
    }

    private fun encodeMarketPayload(source: TranslatedMarketMetadata): String {
        val obj = buildJsonObject {
            put("title", source.title)
            put("description", source.description)
            put("detail", source.detail)
        }
        return json.encodeToString(JsonObject.serializer(), obj)
    }

    private fun encodePackagePayload(source: TranslatedPackageMetadata): String {
        val sortedTools = source.toolDescriptions.entries.sortedBy { it.key }
        val obj = buildJsonObject {
            put("displayName", source.displayName)
            put("description", source.description)
            put(
                "toolDescriptions",
                buildJsonObject {
                    sortedTools.forEach { (toolName, desc) ->
                        put(toolName, desc)
                    }
                }
            )
        }
        return json.encodeToString(JsonObject.serializer(), obj)
    }

    private fun parseMarketTranslationJson(
        rawOutput: String,
        source: TranslatedMarketMetadata
    ): TranslatedMarketMetadata {
        val localizedContext = LocaleUtils.getLocalizedContext(appContext)
        val extracted = TranslationHeuristics.extractJsonObject(rawOutput)
            ?: throw IllegalStateException(
                localizedContext.getString(R.string.market_translate_error_invalid_json)
            )

        val root = try {
            json.parseToJsonElement(extracted).jsonObject
        } catch (e: Exception) {
            throw IllegalStateException(
                localizedContext.getString(R.string.market_translate_error_invalid_json),
                e
            )
        }

        return TranslatedMarketMetadata(
            title = requireStringField(root, "title", source.title),
            description = requireStringField(root, "description", source.description),
            detail = requireStringField(root, "detail", source.detail)
        )
    }

    private fun parsePackageTranslationJson(
        rawOutput: String,
        source: TranslatedPackageMetadata
    ): TranslatedPackageMetadata {
        val localizedContext = LocaleUtils.getLocalizedContext(appContext)
        val extracted = TranslationHeuristics.extractJsonObject(rawOutput)
            ?: throw IllegalStateException(
                localizedContext.getString(R.string.market_translate_error_invalid_json)
            )

        val root = try {
            json.parseToJsonElement(extracted).jsonObject
        } catch (e: Exception) {
            throw IllegalStateException(
                localizedContext.getString(R.string.market_translate_error_invalid_json),
                e
            )
        }

        val translatedTools = linkedMapOf<String, String>()
        if (source.toolDescriptions.isNotEmpty()) {
            val toolsObject = root["toolDescriptions"] as? JsonObject
                ?: throw IllegalStateException("Missing 'toolDescriptions' object in translation JSON")
            for ((toolName, sourceDesc) in source.toolDescriptions) {
                translatedTools[toolName] = requireStringField(toolsObject, toolName, sourceDesc)
            }
        }

        return TranslatedPackageMetadata(
            displayName = requireStringField(root, "displayName", source.displayName),
            description = requireStringField(root, "description", source.description),
            toolDescriptions = translatedTools
        )
    }

    private fun requireStringField(
        parent: JsonObject,
        key: String,
        sourceValue: String
    ): String {
        val element = parent[key]
        if (element == null) {
            if (sourceValue.isBlank()) {
                return ""
            }
            throw IllegalStateException("Missing '$key' in translation JSON")
        }
        val primitive = element as? JsonPrimitive
            ?: throw IllegalStateException("Field '$key' in translation JSON is not a string")
        if (!primitive.isString) {
            throw IllegalStateException("Field '$key' in translation JSON is not a string")
        }
        return primitive.content.trim()
    }

    private fun validateMarketMetadata(
        source: TranslatedMarketMetadata,
        translated: TranslatedMarketMetadata,
        targetLanguageCode: String
    ): TranslationValidationResult {
        return TranslationHeuristics.validateFields(
            fields = listOf(
                Triple("title", source.title, translated.title),
                Triple("description", source.description, translated.description),
                Triple("detail", source.detail, translated.detail)
            ),
            targetLanguageCode = targetLanguageCode
        )
    }

    private fun validatePackageMetadata(
        source: TranslatedPackageMetadata,
        translated: TranslatedPackageMetadata,
        targetLanguageCode: String
    ): TranslationValidationResult {
        val fields = mutableListOf(
            Triple("displayName", source.displayName, translated.displayName),
            Triple("description", source.description, translated.description)
        )
        for ((toolName, sourceDesc) in source.toolDescriptions) {
            val translatedDesc = translated.toolDescriptions[toolName].orEmpty()
            fields.add(Triple("tool:$toolName", sourceDesc, translatedDesc))
        }
        return TranslationHeuristics.validateFields(
            fields = fields,
            targetLanguageCode = targetLanguageCode
        )
    }

    private fun formatFailureReason(error: Throwable): String {
        val raw = error.message?.trim().orEmpty()
        return raw.ifBlank { error.javaClass.simpleName }
    }

    companion object {
        private const val TAG = "MarketLocalizationService"
        private const val MARKET_PROMPT_VERSION = "market_v1"
        private const val PACKAGE_PROMPT_VERSION = "pkg_v1"
        private const val MAX_CONCURRENT_TRANSLATIONS = 3

        private val PROVIDERS_WITHOUT_REQUIRED_API_KEY = setOf(
            ApiProviderType.MNN,
            ApiProviderType.LLAMA_CPP,
            ApiProviderType.OLLAMA,
            ApiProviderType.LMSTUDIO,
            ApiProviderType.OPENAI_LOCAL,
            ApiProviderType.OPENAI_CODEX,
            ApiProviderType.OTHER
        )

        @Volatile
        private var instance: MarketLocalizationService? = null

        fun getInstance(context: Context): MarketLocalizationService {
            return instance ?: synchronized(this) {
                instance ?: MarketLocalizationService(context).also { instance = it }
            }
        }
    }
}

fun LocalizedText.hasExplicitLocaleMatch(languageCode: String): Boolean {
    val normalized = languageCode.trim().lowercase(Locale.ROOT)
    if (normalized.isBlank()) return false
    val primary = normalized.substringBefore('-')
    return values.keys.any { key ->
        val normalizedKey = key.trim().lowercase(Locale.ROOT)
        normalizedKey == normalized || normalizedKey == primary
    }
}
