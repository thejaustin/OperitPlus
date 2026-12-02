package com.ai.assistance.operit.data.localization

import android.content.Context
import com.ai.assistance.operit.util.AppLogger
import java.io.File
import java.security.MessageDigest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

@Serializable
data class TranslationCacheEntry(
    val key: String,
    val value: String,
    val updatedAtMs: Long
)

@Serializable
private data class TranslationCacheSnapshot(
    val version: Int = 1,
    val entries: List<TranslationCacheEntry> = emptyList()
)

/**
 * Thread-safe persistent LRU cache and opt-in preference store for Market & Plugin translations.
 */
class MarketTranslationCache private constructor(context: Context) {

    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val cacheFile = File(appContext.filesDir, CACHE_FILE_NAME)
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    private val mutex = Mutex()
    private val memoryCache = LinkedHashMap<String, TranslationCacheEntry>(64, 0.75f, true)
    private var loadedFromDisk = false

    fun isAutoTranslateMarketEnabled(): Boolean {
        return prefs.getBoolean(KEY_AUTO_TRANSLATE_MARKET, false)
    }

    fun setAutoTranslateMarketEnabled(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_AUTO_TRANSLATE_MARKET, enabled).apply()
    }

    fun computeCacheKey(
        promptVersion: String,
        targetLocale: String,
        sourceText: String
    ): String {
        val input = "$promptVersion|$targetLocale|$sourceText"
        val digest = MessageDigest.getInstance("SHA-256").digest(input.toByteArray(Charsets.UTF_8))
        return buildString(digest.size * 2) {
            for (byte in digest) {
                append(String.format("%02x", byte))
            }
        }
    }

    suspend fun get(key: String): String? {
        return mutex.withLock {
            ensureLoadedLocked()
            memoryCache[key]?.value
        }
    }

    suspend fun put(key: String, value: String) {
        mutex.withLock {
            ensureLoadedLocked()
            memoryCache[key] = TranslationCacheEntry(
                key = key,
                value = value,
                updatedAtMs = System.currentTimeMillis()
            )
            trimToCapacityLocked()
            persistLocked()
        }
    }

    suspend fun remove(key: String) {
        mutex.withLock {
            ensureLoadedLocked()
            if (memoryCache.remove(key) != null) {
                persistLocked()
            }
        }
    }

    suspend fun clear() {
        mutex.withLock {
            memoryCache.clear()
            loadedFromDisk = true
            withContext(Dispatchers.IO) {
                runCatching {
                    if (cacheFile.exists()) {
                        cacheFile.delete()
                    }
                }.onFailure { error ->
                    AppLogger.w(TAG, "Failed to delete translation cache file: ${error.message}")
                }
            }
        }
    }

    private suspend fun ensureLoadedLocked() {
        if (loadedFromDisk) return
        loadedFromDisk = true

        val snapshot = withContext(Dispatchers.IO) {
            if (!cacheFile.exists()) {
                return@withContext null
            }
            runCatching {
                val content = cacheFile.readText(Charsets.UTF_8)
                if (content.isBlank()) {
                    null
                } else {
                    json.decodeFromString<TranslationCacheSnapshot>(content)
                }
            }.onFailure { error ->
                AppLogger.w(TAG, "Failed to read translation cache, starting fresh: ${error.message}")
            }.getOrNull()
        }

        if (snapshot != null) {
            snapshot.entries
                .sortedBy { it.updatedAtMs }
                .forEach { entry ->
                    if (entry.key.isNotBlank() && entry.value.isNotBlank()) {
                        memoryCache[entry.key] = entry
                    }
                }
            trimToCapacityLocked()
        }
    }

    private fun trimToCapacityLocked() {
        while (memoryCache.size > MAX_ENTRIES) {
            val eldestKey = memoryCache.entries.firstOrNull()?.key ?: break
            memoryCache.remove(eldestKey)
        }
    }

    private suspend fun persistLocked() {
        val snapshot = TranslationCacheSnapshot(
            version = CACHE_SCHEMA_VERSION,
            entries = memoryCache.values.toList()
        )
        val encoded = json.encodeToString(snapshot)

        withContext(Dispatchers.IO) {
            runCatching {
                val parent = cacheFile.parentFile
                if (parent != null && !parent.exists()) {
                    parent.mkdirs()
                }
                val tempFile = File(cacheFile.parentFile, "$CACHE_FILE_NAME.tmp")
                tempFile.writeText(encoded, Charsets.UTF_8)
                if (!tempFile.renameTo(cacheFile)) {
                    cacheFile.writeText(encoded, Charsets.UTF_8)
                    tempFile.delete()
                }
            }.onFailure { error ->
                AppLogger.e(TAG, "Failed to persist translation cache", error)
            }
        }
    }

    companion object {
        private const val TAG = "MarketTranslationCache"
        private const val PREFS_NAME = "operitplus_localization_prefs"
        private const val KEY_AUTO_TRANSLATE_MARKET = "auto_translate_market_enabled"
        private const val CACHE_FILE_NAME = "operitplus_translation_cache.json"
        private const val CACHE_SCHEMA_VERSION = 1
        const val MAX_ENTRIES = 500

        @Volatile
        private var instance: MarketTranslationCache? = null

        fun getInstance(context: Context): MarketTranslationCache {
            return instance ?: synchronized(this) {
                instance ?: MarketTranslationCache(context).also { instance = it }
            }
        }
    }
}
