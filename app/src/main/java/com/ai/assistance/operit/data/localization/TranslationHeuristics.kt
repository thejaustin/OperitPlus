package com.ai.assistance.operit.data.localization

import java.util.Locale

data class TranslationValidationResult(
    val isValid: Boolean,
    val issues: List<String> = emptyList()
) {
    val summary: String
        get() = issues.joinToString("; ")
}

/**
 * Stax Tier-1 deterministic post-translation validator.
 * Rejects blank outputs, dropped placeholders/URLs, unbalanced code fences,
 * and untranslated CJK text for non-CJK target locales before anything is cached.
 */
object TranslationHeuristics {

    private val PRINTF_PLACEHOLDER_REGEX =
        Regex("%(?!%)(?:\\d+\\\$)?[-+# 0,(]*\\d*(?:\\.\\d+)?[bBhHsScCdoxXeEfgGaAtTn]")

    private val BRACE_PLACEHOLDER_REGEX =
        Regex("\\{(?:\\d+|[a-zA-Z_][a-zA-Z0-9_.-]*)\\}")

    private val URL_REGEX =
        Regex("https?://[^\\s<>()\\[\\]\"'`]+")

    private val FENCED_CODE_BLOCK_REGEX =
        Regex("```[\\s\\S]*?```")

    private val INLINE_CODE_REGEX =
        Regex("`[^`\\n]+`")

    private val THINK_BLOCK_REGEX =
        Regex("<think>[\\s\\S]*?</think>", RegexOption.IGNORE_CASE)

    private val NON_CJK_PRIMARY_EXCLUDED = setOf("zh", "ja")

    fun containsCjk(text: String): Boolean {
        for (ch in text) {
            if (isCjkIdeograph(ch)) {
                return true
            }
        }
        return false
    }

    fun countCjkChars(text: String): Int {
        var count = 0
        for (ch in text) {
            if (isCjkIdeograph(ch)) {
                count++
            }
        }
        return count
    }

    fun isNonCjkTargetLanguage(languageCode: String): Boolean {
        val primary = languageCode.trim().lowercase(Locale.ROOT).substringBefore('-')
        return primary.isNotBlank() && primary !in NON_CJK_PRIMARY_EXCLUDED
    }

    fun validateField(
        source: String,
        translated: String,
        targetLanguageCode: String,
        fieldName: String = "text"
    ): TranslationValidationResult {
        if (source.isBlank()) {
            return TranslationValidationResult(isValid = true)
        }

        val issues = mutableListOf<String>()

        if (translated.isBlank()) {
            issues.add("$fieldName is blank")
            return TranslationValidationResult(isValid = false, issues = issues)
        }

        val sourceFenceCount = countCodeFenceMarkers(source)
        val translatedFenceCount = countCodeFenceMarkers(translated)
        if (translatedFenceCount % 2 != 0) {
            issues.add("$fieldName has unbalanced code fences")
        } else if (sourceFenceCount > 0 && sourceFenceCount % 2 == 0 && translatedFenceCount < sourceFenceCount) {
            issues.add("$fieldName dropped code fence block(s)")
        }

        val sourceUrls = extractUrls(source)
        val missingUrls = sourceUrls.filterNot { translated.contains(it) }
        if (missingUrls.isNotEmpty()) {
            issues.add("$fieldName dropped URL(s): ${missingUrls.joinToString(", ")}")
        }

        val sourceNoCodeOrUrls = URL_REGEX.replace(stripFencedCode(source), "")
        val translatedNoCodeOrUrls = URL_REGEX.replace(stripFencedCode(translated), "")

        val missingPrintf = findMissingTokens(
            expected = extractMatches(PRINTF_PLACEHOLDER_REGEX, sourceNoCodeOrUrls),
            actual = extractMatches(PRINTF_PLACEHOLDER_REGEX, translatedNoCodeOrUrls)
        )
        if (missingPrintf.isNotEmpty()) {
            issues.add("$fieldName dropped format placeholder(s): ${missingPrintf.joinToString(", ")}")
        }

        val missingBraces = findMissingTokens(
            expected = extractMatches(BRACE_PLACEHOLDER_REGEX, stripFencedCode(source)),
            actual = extractMatches(BRACE_PLACEHOLDER_REGEX, stripFencedCode(translated))
        )
        if (missingBraces.isNotEmpty()) {
            issues.add("$fieldName dropped template placeholder(s): ${missingBraces.joinToString(", ")}")
        }

        if (isNonCjkTargetLanguage(targetLanguageCode)) {
            val sourceProse = stripInlineCode(stripFencedCode(source))
            val translatedProse = stripInlineCode(stripFencedCode(translated))
            val sourceCjkCount = countCjkChars(sourceProse)
            val translatedCjkCount = countCjkChars(translatedProse)

            if (sourceCjkCount > 0 && translatedCjkCount > 0) {
                val retainedRatio = translatedCjkCount.toDouble() / sourceCjkCount.toDouble()
                val unchanged = translated.trim() == source.trim()
                if (unchanged || translatedCjkCount >= 6 || retainedRatio >= 0.35) {
                    issues.add(
                        "$fieldName retains untranslated CJK text ($translatedCjkCount/$sourceCjkCount chars)"
                    )
                }
            }
        }

        return TranslationValidationResult(
            isValid = issues.isEmpty(),
            issues = issues
        )
    }

    fun validateFields(
        fields: List<Triple<String, String, String>>,
        targetLanguageCode: String
    ): TranslationValidationResult {
        val allIssues = mutableListOf<String>()
        for ((fieldName, source, translated) in fields) {
            val result = validateField(
                source = source,
                translated = translated,
                targetLanguageCode = targetLanguageCode,
                fieldName = fieldName
            )
            if (!result.isValid) {
                allIssues.addAll(result.issues)
            }
        }
        return TranslationValidationResult(
            isValid = allIssues.isEmpty(),
            issues = allIssues
        )
    }

    fun extractJsonObject(rawOutput: String): String? {
        val withoutThink = THINK_BLOCK_REGEX.replace(rawOutput, "").trim()
        if (withoutThink.isBlank()) {
            return null
        }

        val stripped =
            if (withoutThink.startsWith("```")) {
                val firstNewline = withoutThink.indexOf('\n')
                val lastFence = withoutThink.lastIndexOf("```")
                if (firstNewline > 0 && lastFence > firstNewline) {
                    withoutThink.substring(firstNewline + 1, lastFence).trim()
                } else {
                    withoutThink
                }
            } else {
                withoutThink
            }

        val start = stripped.indexOf('{')
        val end = stripped.lastIndexOf('}')
        if (start < 0 || end <= start) {
            return null
        }
        return stripped.substring(start, end + 1)
    }

    private fun isCjkIdeograph(ch: Char): Boolean {
        return ch in '\u4E00'..'\u9FFF' ||
            ch in '\u3400'..'\u4DBF' ||
            ch in '\uF900'..'\uFAFF'
    }

    private fun stripFencedCode(text: String): String {
        return FENCED_CODE_BLOCK_REGEX.replace(text, " ")
    }

    private fun stripInlineCode(text: String): String {
        return INLINE_CODE_REGEX.replace(text, " ")
    }

    private fun countCodeFenceMarkers(text: String): Int {
        var count = 0
        var index = 0
        while (true) {
            val found = text.indexOf("```", index)
            if (found < 0) break
            count++
            index = found + 3
        }
        return count
    }

    private fun extractUrls(text: String): List<String> {
        return URL_REGEX.findAll(text)
            .map { match ->
                match.value.trimEnd('.', ',', ';', ':', '!', '?')
            }
            .filter { it.isNotBlank() }
            .distinct()
            .toList()
    }

    private fun extractMatches(regex: Regex, text: String): List<String> {
        return regex.findAll(text).map { it.value }.toList()
    }

    private fun findMissingTokens(expected: List<String>, actual: List<String>): List<String> {
        if (expected.isEmpty()) return emptyList()
        val actualCounts = actual.groupingBy { it }.eachCount().toMutableMap()
        val missing = mutableListOf<String>()
        for (token in expected) {
            val remaining = actualCounts[token] ?: 0
            if (remaining > 0) {
                actualCounts[token] = remaining - 1
            } else {
                missing.add(token)
            }
        }
        return missing.distinct()
    }
}
