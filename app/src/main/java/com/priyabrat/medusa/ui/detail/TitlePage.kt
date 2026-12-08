package com.priyabrat.medusa.ui.detail

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.BringIntoViewSpec
import androidx.compose.foundation.gestures.LocalBringIntoViewSpec
import androidx.compose.foundation.border
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.tv.material3.Text
import com.priyabrat.medusa.R
import com.priyabrat.medusa.ui.components.ArtPlaceholder
import com.priyabrat.medusa.ui.components.Icon
import com.priyabrat.medusa.ui.components.MedusaIcons
import com.priyabrat.medusa.ui.components.OptionRow
import com.priyabrat.medusa.ui.components.OptionsDialog
import com.priyabrat.medusa.ui.components.Pill
import com.priyabrat.medusa.ui.components.RatingBadge
import com.priyabrat.medusa.ui.components.TrailerLayer
import com.priyabrat.medusa.ui.components.WatchButton
import com.priyabrat.medusa.ui.components.WatchedToggle
import com.priyabrat.medusa.ui.components.rememberOpenLink
import com.priyabrat.medusa.ui.model.TitleDetail
import com.priyabrat.medusa.ui.theme.Dimens
import com.priyabrat.medusa.ui.theme.MedusaColors
import com.priyabrat.medusa.ui.theme.MedusaType
import com.priyabrat.medusa.ui.theme.Motion
import com.priyabrat.medusa.ui.universes.ServiceChip
import kotlinx.coroutines.launch

/**
 * The title page (v1.3.31), in place of the old side panel everywhere. It grows out of the card or carousel that opened
 * it ([origin], window bounds) into the whole screen, and the trailer that was playing there keeps playing behind
 * it (SharedTrailerPlayer hand-off); otherwise the backdrop shows and the trailer starts after a moment.
 * Over the video: genres, title, year and length, ratings, synopsis, then Watch now, Mark watched, Interested and
 * Trailer. Down scrolls to the details: facts, where it streams in India, rent prices. Back closes it, shrinking back
 * into where it came from.
 *
 * Speed: the grow and the fades are read in drawing only (graphicsLayer), and the page below is hidden by the shell
 * once this covers the screen, so the TV draws one page, not two.
 */
@OptIn(ExperimentalLayoutApi::class, ExperimentalFoundationApi::class)
@Composable
fun TitlePage(
    detail: TitleDetail?,
    actions: DetailActions,
    origin: Rect?,
    onCovered: (Boolean) -> Unit,
    onClose: () -> Unit,
) {
    val openLink = rememberOpenLink()
    val grow = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    var closing by remember { mutableStateOf(false) }
    fun close() {
        if (closing) return
        closing = true
        onCovered(false)
        scope.launch {
            grow.animateTo(0f, tween(Motion.TitlePageMs, easing = Motion.Ease))
            onClose()
        }
    }
    BackHandler { close() }
    LaunchedEffect(Unit) {
        grow.animateTo(1f, tween(Motion.TitlePageMs, easing = Motion.Ease))
        onCovered(true)
    }

    val firstButton = remember { FocusRequester() }
    var chooserOpen by remember { mutableStateOf(false) }
    var trailerShown by remember { mutableStateOf(false) }
    var trailerOver by remember { mutableStateOf(false) }
    val density = LocalDensity.current
    val radius = with(density) { 12.dp.toPx() }

    BoxWithConstraints(
        Modifier
            .fillMaxSize()
            .focusGroup()
            // Focus stays on the page while it is open.
            .focusProperties { onExit = { cancelFocusChange() } },
    ) {
        val screenH = maxHeight
        val fullW = constraints.maxWidth.toFloat()
        val fullH = constraints.maxHeight.toFloat()
        // Black behind, fading in with the grow.
        Box(Modifier.fillMaxSize().graphicsLayer { alpha = grow.value; compositingStrategy = CompositingStrategy.ModulateAlpha }.background(MedusaColors.Bg))

        // The picture: the whole screen, scaled and clipped to the origin's rectangle at the start of the grow.
        Box(
            Modifier
                .fillMaxSize()
                .graphicsLayer {
                    val p = grow.value
                    val o = origin
                    if (o != null && o.width > 0f) {
                        val s0 = o.width / fullW
                        val s = s0 + (1f - s0) * p
                        transformOrigin = TransformOrigin(0f, 0f)
                        scaleX = s; scaleY = s
                        // The picture's centre goes from the origin's centre to the screen's.
                        val cx = o.center.x + (fullW / 2 - o.center.x) * p
                        val cy = o.center.y + (fullH / 2 - o.center.y) * p
                        translationX = cx - fullW * s / 2
                        translationY = cy - fullH * s / 2
                        // Clip to the origin's height (in the picture's own units) growing to the full height.
                        val h0 = (o.height / s0).coerceAtMost(fullH)
                        val h = h0 + (fullH - h0) * p
                        shape = CenterBand(h, radius * (1f - p) / s)
                        clip = true
                    } else {
                        alpha = p
                        val s = 0.96f + 0.04f * p
                        scaleX = s; scaleY = s
                    }
                },
        ) {
            ArtPlaceholder(null, Modifier.fillMaxSize(), tint = Color(0xFF1C2230), url = detail?.backdropUrl)
            val trailerId = detail?.trailerId
            if (trailerId != null && !trailerOver) {
                key(trailerId) {
                    TrailerLayer(
                        videoId = trailerId,
                        paused = closing,
                        dipped = chooserOpen,
                        onEnded = { trailerOver = true },
                        onFailed = { trailerOver = true },
                        onShown = { trailerShown = it },
                        modifier = Modifier.fillMaxSize(),
                    )
                }
            }
        }

        // Text and buttons over the picture, fading in once the page has mostly grown.
        val scroll = rememberScrollState()
        var detailsFocused by remember { mutableStateOf(false) }
        // Down shows the whole details screen and Up goes back to the info over the video. The scroll is set here,
        // not by bring-into-view, which on a TV slides the focused button towards the middle and cuts off the video.
        LaunchedEffect(detailsFocused) { scroll.animateScrollTo(if (detailsFocused) scroll.maxValue else 0) }
        CompositionLocalProvider(LocalBringIntoViewSpec provides NoBringIntoView) {
        Column(
            Modifier
                .fillMaxSize()
                // Faded while drawing: a full-screen off-screen copy of the page cost about 8 MB during every opening.
                .graphicsLayer { alpha = ((grow.value - 0.5f) * 2f).coerceIn(0f, 1f); compositingStrategy = CompositingStrategy.ModulateAlpha }
                .verticalScroll(scroll),
        ) {
            // First screen: the info over the video.
            Box(Modifier.fillMaxWidth().height(screenH)) {
                Box(
                    Modifier.fillMaxSize().background(
                        Brush.horizontalGradient(
                            0f to MedusaColors.Bg.copy(alpha = 0.92f),
                            0.45f to MedusaColors.Bg.copy(alpha = 0.55f),
                            0.8f to Color.Transparent,
                        ),
                    ),
                )
                Box(Modifier.fillMaxSize().background(Brush.verticalGradient(0.55f to Color.Transparent, 1f to MedusaColors.Bg)))
                if (detail != null) {
                    Column(
                        Modifier
                            .align(Alignment.BottomStart)
                            .padding(start = Dimens.SafeH, end = Dimens.SafeH, bottom = 40.dp)
                            .widthIn(max = 860.dp),
                        verticalArrangement = Arrangement.spacedBy(Dimens.Gap10),
                    ) {
                        val eyebrow = listOf(detail.kindLine.substringBefore(" · "), detail.genres).filter { it.isNotBlank() }.joinToString(" · ")
                        if (eyebrow.isNotEmpty()) Text(eyebrow.uppercase(), style = MedusaType.Eyebrow, maxLines = 1)
                        Text(detail.title, style = MedusaType.HeroTitle, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 640.dp))
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Dimens.Gap10)) {
                            val line = detail.kindLine.substringAfter(" · ", "")
                            if (line.isNotEmpty()) Text(line, style = MedusaType.MonoStrong)
                            detail.ratings.forEach { RatingBadge(it) }
                        }
                        detail.tagline?.takeIf { it.isNotBlank() }?.let { Text(it, style = MedusaType.Body, fontStyle = FontStyle.Italic, maxLines = 1) }
                        Text(detail.overview, style = MedusaType.BodyStrong, maxLines = 4, overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 540.dp))
                        Row(
                            Modifier.padding(top = Dimens.Gap8),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(Dimens.Gap12),
                        ) {
                            if (detail.watchOptions.isNotEmpty()) {
                                WatchButton(
                                    detail.watchLabel,
                                    detail.watchOptions.map { it.monogram },
                                    onClick = { if (detail.watchOptions.size > 1) chooserOpen = true else openLink(detail.watchOptions.first().url) },
                                    modifier = Modifier.focusRequester(firstButton),
                                )
                            }
                            WatchedToggle(
                                on = detail.watched,
                                onClick = { actions.onWatched(detail.id, !detail.watched) },
                                label = stringResource(if (detail.watched) R.string.watched else R.string.mark_watched),
                                modifier = if (detail.watchOptions.isEmpty()) Modifier.focusRequester(firstButton) else Modifier,
                            )
                            Pill(
                                stringResource(R.string.interested),
                                { actions.onInterested(detail.id, !detail.interested) },
                                selected = detail.interested,
                                icon = if (detail.interested) MedusaIcons.HeartFilled else MedusaIcons.Heart,
                                height = Dimens.HeroBtn,
                            )
                            if (detail.trailerUrl != null) {
                                Pill(stringResource(R.string.trailer), { openLink(detail.trailerUrl) }, monogram = "youtube", height = Dimens.HeroBtn)
                            }
                        }
                    }
                }
            }
            // Second screen: the details, reached with Down.
            if (detail != null) {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .background(MedusaColors.Bg)
                        .onFocusChanged { detailsFocused = it.isFocused }
                        .focusProperties { up = firstButton }
                        .focusable()
                        .padding(horizontal = Dimens.SafeH, vertical = Dimens.Gap28),
                    verticalArrangement = Arrangement.spacedBy(Dimens.Gap8),
                ) {
                    Text(stringResource(R.string.details), style = MedusaType.ShelfTitle, color = if (detailsFocused) MedusaColors.FgStrong else MedusaColors.Fg)
                    detail.facts.forEach { fact ->
                        Row {
                            Text(fact.label, style = MedusaType.Small, modifier = Modifier.width(150.dp))
                            Text(fact.value, style = MedusaType.Small, color = MedusaColors.Fg)
                        }
                    }
                    if (detail.streaming.isNotEmpty()) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(stringResource(R.string.streaming_in_india), style = MedusaType.Small, modifier = Modifier.width(150.dp))
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                detail.streaming.forEach { ServiceChip(it) }
                            }
                        }
                    }
                    detail.rentPrices.forEach { price ->
                        Row {
                            Text(price.label, style = MedusaType.Small, modifier = Modifier.width(150.dp))
                            Text(price.value, style = MedusaType.Small, color = MedusaColors.Fg)
                        }
                    }
                }
            }
        }
        }
    }

    if (chooserOpen && detail != null) {
        OptionsDialog(
            title = stringResource(R.string.watch_now),
            rows = detail.watchOptions.map { OptionRow(it.id, it.service, it.kind, it.monogram, 0xFF26262EL) },
            onPick = { row -> chooserOpen = false; openLink(detail.watchOptions.firstOrNull { it.id == row.id }?.url) },
            onDismiss = { chooserOpen = false },
        )
    }
    LaunchedEffect(detail != null) { if (detail != null) runCatching { firstButton.requestFocus() } }
}

/** Focus never scrolls the title page by itself: [TitlePage] sets the scroll. */
@OptIn(ExperimentalFoundationApi::class)
private val NoBringIntoView = object : BringIntoViewSpec {
    override fun calculateScrollDistance(offset: Float, size: Float, containerSize: Float) = 0f
}

/** A band of [height] across the middle of the layer, with rounded corners: the grow's clip. */
private class CenterBand(private val height: Float, private val radius: Float) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline {
        val top = (size.height - height) / 2
        return Outline.Rounded(RoundRect(0f, top, size.width, top + height, radius, radius))
    }
}
