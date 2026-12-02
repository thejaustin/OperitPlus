package com.ai.assistance.operit.ui.features.packages.market

import com.ai.assistance.operit.R
import com.ai.assistance.operit.data.api.MarketV2Entry
import com.ai.assistance.operit.data.localization.MarketTranslationState

val UnifiedMarketBrowseConfig =
    MarketBrowseSectionConfig(
        searchPlaceholderRes = R.string.artifact_market_search_placeholder,
        headerTitleRes = R.string.available_artifacts_market,
        emptySearchTitleRes = R.string.no_matching_artifacts_found,
        emptyDefaultTitleRes = R.string.no_artifacts_available,
        sortOptions = listOf(
            MarketSortOption.UPDATED,
            MarketSortOption.DOWNLOADS,
            MarketSortOption.LIKES
        )
    )

val UnifiedMarketCategoryConfig =
    MarketBrowseSectionConfig(
        searchPlaceholderRes = R.string.artifact_market_search_placeholder,
        headerTitleRes = R.string.available_artifacts_market,
        emptySearchTitleRes = R.string.no_matching_artifacts_found,
        emptyDefaultTitleRes = R.string.no_artifacts_available,
        sortOptions = listOf(
            MarketSortOption.UPDATED,
            MarketSortOption.DOWNLOADS,
            MarketSortOption.LIKES
        )
    )

fun MarketV2Entry.toUnifiedMarketBrowseEntry(
    installStates: Map<String, MarketInstallProgress>,
    localInstallStates: Map<String, MarketLocalInstallState>,
    onViewDetails: (MarketV2Entry) -> Unit,
    onInstallEntry: (MarketV2Entry) -> Unit,
    translationState: MarketTranslationState? = null,
    canOfferTranslation: Boolean = false,
    onTranslateEntry: (MarketV2Entry) -> Unit = {},
    onToggleOriginal: (String) -> Unit = {}
): MarketBrowseEntry {
    val installState = installStates[id]
    val localState = localInstallStates[id]
    val isToolPkgApiUnsupported = resolveToolPkgApiCompatibility() != null
    val activeTranslation =
        (translationState as? MarketTranslationState.Translated)
            ?.takeIf { !it.showingOriginal }
            ?.metadata
    val displayedTitle = activeTranslation?.title?.takeIf { it.isNotBlank() } ?: title
    val displayedRawDescription =
        activeTranslation?.let { meta ->
            meta.detail.ifBlank { meta.description }
        }?.takeIf { it.isNotBlank() }
            ?: detail.ifBlank { description }
    val translationBadgeState =
        when (translationState) {
            MarketTranslationState.Translating -> MarketBrowseTranslationBadgeState.Translating
            is MarketTranslationState.Translated ->
                MarketBrowseTranslationBadgeState.Translated(showingOriginal = translationState.showingOriginal)
            is MarketTranslationState.Failed ->
                MarketBrowseTranslationBadgeState.Failed(reason = translationState.reason)
            MarketTranslationState.Original,
            null ->
                if (canOfferTranslation) {
                    MarketBrowseTranslationBadgeState.OfferTranslate
                } else {
                    null
                }
        }
    return MarketBrowseEntry(
        model =
            MarketBrowseCardModel(
                title = displayedTitle,
                description = displayedRawDescription.truncateMarketBrowseDescription(),
                logoUrl = logoUrl,
                toolPkgApiVersion =
                    latestVersion
                        ?.takeIf {
                            PublishArtifactType.fromWireValue(type) == PublishArtifactType.PACKAGE
                        }
                        ?.effectiveToolPkgApiVersion(),
                ownerUsername = publisherLogin(),
                thumbsUpCount = likeCount(),
                heartCount = 0,
                downloads = downloadCountValue(),
                showAction = canInstallFromUnifiedMarket(),
                actionState =
                    if (installState != null) {
                        MarketBrowseActionState.Installing(installState.progress)
                    } else if (isToolPkgApiUnsupported) {
                        MarketBrowseActionState.Unavailable(MarketUnavailableKind.Warning)
                    } else {
                        localState.toBrowseActionState()
                    },
                translationBadgeState = translationBadgeState
            ),
        onViewDetails = { onViewDetails(this) },
        onInstall = { onInstallEntry(this) },
        onTranslateClick = { onTranslateEntry(this) },
        onToggleOriginalClick = { onToggleOriginal(id) }
    )
}

private fun MarketLocalInstallState?.toBrowseActionState(): MarketBrowseActionState {
    return when (this?.kind) {
        MarketLocalInstallStateKind.INSTALLED -> MarketBrowseActionState.Installed
        MarketLocalInstallStateKind.UPDATE_AVAILABLE -> MarketBrowseActionState.Updatable
        MarketLocalInstallStateKind.NOT_INSTALLED,
        null -> MarketBrowseActionState.Available
    }
}

private fun MarketV2Entry.publisherLogin(): String {
    return publisher?.login?.ifBlank { author?.login.orEmpty() }
        ?.ifBlank { publisherId.removePrefix("gh_").ifBlank { authorId.removePrefix("gh_") } }
        .orEmpty()
}

private fun MarketV2Entry.downloadCountValue(): Int {
    return stats?.downloads ?: downloadCount.takeIf { it > 0 } ?: downloads
}

private fun MarketV2Entry.likeCount(): Int {
    return stats?.likes ?: reactions.sumOf { reaction ->
        val key = reaction.reaction.ifBlank { reaction.content }
        if (key == "+1" || key.equals("like", ignoreCase = true)) reaction.total.coerceAtLeast(1) else 0
    }
}

private fun String.truncateMarketBrowseDescription(maxLength: Int = 100): String {
    return if (length > maxLength) {
        take(maxLength) + "..."
    } else {
        this
    }
}
