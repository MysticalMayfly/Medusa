package com.priyabrat.medusa.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.lazy.LazyListPrefetchStrategy
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.layout.layout
import androidx.compose.foundation.gestures.BringIntoViewSpec
import androidx.compose.foundation.gestures.LocalBringIntoViewSpec
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.RectangleShape
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import coil3.request.transformations
import androidx.tv.material3.Text
import com.priyabrat.medusa.ui.model.ContinueItem
import com.priyabrat.medusa.ui.model.Shelf
import com.priyabrat.medusa.ui.model.TitleCard
import com.priyabrat.medusa.ui.theme.Dimens
import com.priyabrat.medusa.ui.theme.MedusaColors
import com.priyabrat.medusa.ui.theme.MedusaType
import com.priyabrat.medusa.ui.theme.Motion
import com.priyabrat.medusa.ui.theme.Shapes

/**
 * Placeholder artwork (.pc-img.ph): a soft gradient with the title in the middle.
 * Stage 2 replaces this with the real poster or backdrop image.
 */
@Composable
fun ArtPlaceholder(
    label: String?,
    modifier: Modifier = Modifier,
    tint: Color = MedusaColors.Raised,
    shape: Shape = RectangleShape,
    url: String? = null,
    corner: Dp = 0.dp,
) {
    Box(
        modifier.background(Brush.linearGradient(listOf(tint, MedusaColors.Surface)), shape),
        contentAlignment = Alignment.Center,
    ) {
        if (url != null) {
            // The real poster or backdrop from TMDB's image server, over the placeholder while it loads.
            // Speed: rounded corners are cut into the decoded picture once ([corner]), not clipped on every frame.
            // A clipping layer per poster made each scroll frame on the TV's GPU slow (50+ layers on a wall).
            val context = androidx.compose.ui.platform.LocalContext.current
            val px = with(androidx.compose.ui.platform.LocalDensity.current) { corner.toPx() }
            val request = androidx.compose.runtime.remember(url, px) {
                coil3.request.ImageRequest.Builder(context).data(url).apply {
                    if (px > 0f) transformations(coil3.transform.RoundedCornersTransformation(px))
                }.build()
            }
            coil3.compose.AsyncImage(
                model = request,
                contentDescription = null,
                contentScale = androidx.compose.ui.layout.ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        } else if (label != null) {
            Text(
                label,
                style = MedusaType.CardTitle,
                color = MedusaColors.Muted,
                textAlign = TextAlign.Center,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(9.dp),
            )
        }
    }
}

/**
 * A poster (.pc on walls, .tn-item on shelves). Focus lifts it 4 px, scales it to 1.03 and draws a 3 px ring.
 * The Interested heart shows on focus, and stays when the title is marked Interested.
 */
@Composable
fun PosterCard(card: TitleCard, onOpen: (String) -> Unit, modifier: Modifier = Modifier, width: Dp? = Dimens.PosterW) {
    val f = rememberFocusable()
    val focused = f.focused.value
    val src = rememberOpenSource()
    val lift by animateFloatAsState(if (focused) 1f else 0f, tween(Motion.LiftMs, easing = Motion.Ease), label = "lift")
    Column(
        modifier
            .then(if (width != null) Modifier.width(width) else Modifier.fillMaxWidth())
            .openSource(src)
            .tvClick(f) { src.open(card.id, onOpen) },
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Box(
            Modifier
                .fillMaxWidth()
                .aspectRatio(2f / 3f)
                // Lift, scale and the shadow that grows with the lift, all in one layer. Set here
                // (layer phase), the animation only redraws; as .shadow((14 * lift).dp) it rebuilt the
                // whole card on every frame of every focus move.
                .graphicsLayer {
                    translationY = -Motion.PosterLift * density * lift
                    val s = 1f + (Motion.PosterScale - 1f) * lift
                    scaleX = s; scaleY = s
                    shadowElevation = 14.dp.toPx() * lift
                    shape = Shapes.Poster
                    clip = false
                }
                .focusRing(focused, radius = 8.dp, width = 2.5.dp),
        ) {
            // Speed: the rounded art is drawn with its shape instead of clipped (a clip is an extra layer
            // per poster), and the 40 % fade layer is only added to watched titles.
            ArtPlaceholder(
                card.title,
                url = card.posterUrl,
                corner = 8.dp,
                modifier = Modifier
                    .fillMaxSize()
                    .then(
                        if (card.watched) {
                            Modifier.graphicsLayer { alpha = 0.4f; compositingStrategy = CompositingStrategy.ModulateAlpha }
                        } else {
                            Modifier
                        },
                    )
                    .border(1.dp, MedusaColors.Line, Shapes.Poster),
                shape = Shapes.Poster,
            )
            if (card.badge != null) {
                Text(
                    card.badge,
                    style = MedusaType.Small,
                    color = Color.White,
                    maxLines = 1,
                    modifier = Modifier
                        .align(Alignment.TopStart)
                        .padding(5.dp)
                        .background(Color(0xB8000000), Shapes.Pill)
                        .padding(horizontal = 6.dp, vertical = 2.dp),
                )
            }
            androidx.compose.animation.AnimatedVisibility(
                visible = focused || card.interested,
                enter = fadeIn(tween(Motion.HeartMs)),
                exit = fadeOut(tween(Motion.HeartMs)),
                modifier = Modifier.align(Alignment.TopEnd).padding(5.dp),
            ) {
                Box(
                    Modifier.size(Dimens.HeartBtn).background(MedusaColors.CardScrim, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        if (card.interested) MedusaIcons.HeartFilled else MedusaIcons.Heart,
                        if (card.interested) MedusaColors.Accent else Color.White,
                        11.dp,
                    )
                }
            }
            if (card.progress != null) {
                ProgressLine(
                    card.progress,
                    MedusaColors.Accent,
                    Modifier.align(Alignment.BottomCenter).fillMaxWidth(),
                    height = 3.dp,
                    track = Color.White.copy(alpha = 0.25f),
                )
            }
        }
        Text(
            card.title,
            style = MedusaType.PosterTitle,
            color = if (card.watched) MedusaColors.Muted else MedusaColors.Fg,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(top = 4.dp),
        )
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            if (card.dotArgb != null) Box(Modifier.size(5.dp).background(Color(card.dotArgb), CircleShape))
            Text(card.subtitle, style = MedusaType.PosterSub, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/** Shelf heading (.tn-rhead): title, optional small count, optional "See all". */
@Composable
fun ShelfHeader(title: String, modifier: Modifier = Modifier, count: Int? = null, dotArgb: Long? = null, seeAll: String? = null, onSeeAll: (() -> Unit)? = null) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (dotArgb != null) Box(Modifier.size(7.dp).background(Color(dotArgb), CircleShape))
        Text(title, style = MedusaType.ShelfTitle)
        if (count != null) Text(count.toString(), style = MedusaType.Mono, color = MedusaColors.Faint)
        if (seeAll != null && onSeeAll != null) LinkPill(seeAll, onSeeAll)
    }
}

/**
 * A sideways-scrolling row of titles (.tn-row), Netflix / Prime Video style (b31): bigger posters, about six across,
 * and the focused one opens into a landscape card ([ShelfCard]).
 *
 * No position memory (Prince, 2026-12-05): entering a row always lands on its first title, and a row scrolls back
 * to its start once focus leaves it. Focus stays in the first slot and the titles move through it (Prince, 2026-12-06).
 * No "See all" (Prince, 2026-12-06).
 *
 * Speed: when the page is about to scroll a shelf into view, Compose builds it ahead of time in the idle gaps
 * between frames; prefetching a whole screen width of cards moves that work out of the scroll.
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ShelfRow(shelf: Shelf, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    val rowState = rememberLazyListState(prefetchStrategy = remember { LazyListPrefetchStrategy(nestedPrefetchItemCount = CardsPerScreen) })
    val first = remember { FocusRequester() }
    val scope = rememberCoroutineScope()
    Column(modifier.fillMaxWidth()) {
        ShelfHeader(
            shelf.title,
            Modifier.padding(horizontal = Dimens.SafeH),
            count = shelf.count,
            dotArgb = shelf.dotArgb,
        )
        // The focused title always sits in the first slot: the row scrolls the titles through it.
        val firstSlot = with(LocalDensity.current) { Dimens.SafeH.toPx() }
        val spec = remember(firstSlot) { FirstSlot(firstSlot) }
        CompositionLocalProvider(LocalBringIntoViewSpec provides spec) {
        LazyRow(
            modifier = Modifier
                .fillMaxWidth()
                .onFocusChanged { if (!it.hasFocus && (rowState.firstVisibleItemIndex > 0 || rowState.firstVisibleItemScrollOffset > 0)) scope.launch { rowState.scrollToItem(0) } }
                .focusProperties { onEnter = { if (shelf.items.isNotEmpty()) first.requestFocus() } },
            state = rowState,
            contentPadding = PaddingValues(start = Dimens.SafeH, end = Dimens.SafeH, top = 10.dp, bottom = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(Dimens.Gap16),
        ) {
            itemsIndexed(shelf.items, key = { _, it -> it.id }, contentType = { _, _ -> "card" }) { i, card ->
                ShelfCard(card, onOpen, if (i == 0) Modifier.focusRequester(first) else Modifier)
            }
        }
        }
    }
}

/** Scrolls a row so the focused title's left edge lands on the first slot, [slot] px in from the screen's edge. */
@OptIn(ExperimentalFoundationApi::class)
private class FirstSlot(private val slot: Float) : BringIntoViewSpec {
    override fun calculateScrollDistance(offset: Float, size: Float, containerSize: Float) = offset - slot
}

/**
 * A title on a shelf (b31). At rest: a 2:3 poster the row's full height. Focused: it turns into a rounded 16:9 card,
 * wider and shorter, showing the backdrop, and after [PreviewDelayMs] of resting on it the trailer plays in it (quick
 * scrolling never loads a video). Its title, year and length, ratings and synopsis show under it.
 * OK opens the title page, which grows out of this card and keeps the trailer playing.
 *
 * Speed: the width and fades are read in layout and drawing only, so focusing a card never rebuilds the row.
 */
@Composable
fun ShelfCard(card: TitleCard, onOpen: (String) -> Unit, modifier: Modifier = Modifier) {
    val f = rememberFocusable()
    val focused = f.focused.value
    val src = rememberOpenSource()
    val open = remember { androidx.compose.animation.core.Animatable(0f) }
    LaunchedEffect(focused) { open.animateTo(if (focused) 1f else 0f, tween(Motion.CardOpenMs, easing = Motion.Ease)) }
    // The trailer only after resting on the card, and never while something covers the page.
    val covered = LocalTrailersPaused.current
    var preview by remember { mutableStateOf(false) }
    LaunchedEffect(focused, card.trailerId) {
        preview = false
        if (focused && card.trailerId != null) { delay(PreviewDelayMs); preview = true }
    }
    var trailerShown by remember { mutableStateOf(false) }
    val minW = Dimens.ShelfCardW
    val maxW = Dimens.ShelfCardOpenW
    val maxH = Dimens.ShelfRowH
    val minH = Dimens.ShelfCardH
    Box(
        modifier
            .layout { m, c ->
                val w = (minW + (maxW - minW) * open.value).roundToPx()
                val p = m.measure(c.copy(minWidth = w, maxWidth = w))
                layout(w, p.height) { p.place(0, 0) }
            }
            .height(maxH),
    ) {
        Box(
            Modifier
                .fillMaxWidth()
                // A poster of the row's full height that turns into a shorter 16:9 card, its details showing under it.
                .layout { m, c ->
                    val h = (maxH - (maxH - minH) * open.value).roundToPx()
                    val p = m.measure(c.copy(minHeight = h, maxHeight = h))
                    layout(p.width, h) { p.place(0, 0) }
                }
                .focusRing(focused, radius = 12.dp, width = 2.5.dp)
                .graphicsLayer {
                    shape = CardShape
                    clip = true
                    shadowElevation = 16.dp.toPx() * open.value
                }
                .background(MedusaColors.Raised)
                .openSource(src)
                .tvClick(f) { src.open(card.id, onOpen) },
        ) {
            // The poster fades out as the card opens; the backdrop (loaded only once focused) fades in.
            ArtPlaceholder(
                card.title,
                url = card.posterUrl,
                modifier = Modifier
                    .fillMaxSize()
                    .graphicsLayer {
                        alpha = (1f - open.value) * if (card.watched) 0.4f else 1f
                        compositingStrategy = CompositingStrategy.ModulateAlpha
                    },
            )
            if (focused || open.value > 0f) {
                ArtPlaceholder(
                    card.title,
                    url = card.backdropUrl ?: card.posterUrl,
                    modifier = Modifier
                        .fillMaxSize()
                        .graphicsLayer { alpha = open.value; compositingStrategy = CompositingStrategy.ModulateAlpha },
                )
            }
            if (preview && !covered && card.trailerId != null) {
                key(card.id) {
                    TrailerLayer(
                        videoId = card.trailerId,
                        paused = false,
                        dipped = false,
                        onEnded = { preview = false },
                        onFailed = { preview = false },
                        onShown = { trailerShown = it },
                        modifier = Modifier.fillMaxSize(),
                    )
                }
            }
            // A soft fade at the bottom so the watched mark and progress read over any picture.
            if (card.watched) {
                Box(
                    Modifier
                        .align(Alignment.TopEnd)
                        .padding(7.dp)
                        .size(20.dp)
                        .background(MedusaColors.Gold, CircleShape),
                    contentAlignment = Alignment.Center,
                ) { Icon(MedusaIcons.Check, Color(0xFF1A1405), 12.dp) }
            } else if (card.interested) {
                Box(
                    Modifier.align(Alignment.TopEnd).padding(7.dp).size(Dimens.HeartBtn).background(MedusaColors.CardScrim, CircleShape),
                    contentAlignment = Alignment.Center,
                ) { Icon(MedusaIcons.HeartFilled, MedusaColors.Accent, 11.dp) }
            }
            if (card.badge != null) {
                Text(
                    card.badge, style = MedusaType.Small, color = Color.White, maxLines = 1,
                    modifier = Modifier.align(Alignment.TopStart).padding(7.dp).background(Color(0xB8000000), Shapes.Pill).padding(horizontal = 6.dp, vertical = 2.dp),
                )
            }
            if (card.progress != null) {
                ProgressLine(card.progress, MedusaColors.Accent, Modifier.align(Alignment.BottomCenter).fillMaxWidth(), height = 3.dp, track = Color.White.copy(alpha = 0.25f))
            }
        }
        // Details under the focused card, in the height its poster gave up, so the row never changes height.
        Box(Modifier.align(Alignment.BottomStart).fillMaxWidth().height(Dimens.ShelfDetailsH).padding(top = 8.dp)) {
            if (focused || open.value > 0f) {
                Column(
                    Modifier.graphicsLayer { alpha = open.value; compositingStrategy = CompositingStrategy.ModulateAlpha },
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(card.title, style = MedusaType.CardTitle, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                        if (card.meta.isNotEmpty()) Text(card.meta, style = MedusaType.Mono, color = MedusaColors.Muted, maxLines = 1)
                        card.ratings.take(2).forEach { RatingBadge(it) }
                    }
                    if (card.overview.isNotEmpty()) {
                        Text(card.overview, style = MedusaType.Small, color = MedusaColors.Muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}

/** How long a card must keep focus before its trailer starts loading. */
private const val PreviewDelayMs = 2_000L

/** Cards across the screen at once (960 dp; one open card plus the posters beside it): about 6. */
private const val CardsPerScreen = 7

private val CardShape = androidx.compose.foundation.shape.RoundedCornerShape(12.dp)

/** Continue watching (.tn-c): a 16:9 still with a progress bar, then a button to tick the next episode. */
@Composable
fun ContinueCard(item: ContinueItem, onOpen: (String) -> Unit, onTick: (String) -> Unit) {
    val f = rememberFocusable()
    val focused = f.focused.value
    val lift by animateFloatAsState(if (focused) 1f else 0f, tween(Motion.LiftMs, easing = Motion.Ease), label = "clift")
    val src = rememberOpenSource()
    Column(Modifier.width(Dimens.ContinueW), verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Column(Modifier.openSource(src).tvClick(f) { src.open(item.id, onOpen) }) {
            ArtPlaceholder(
                item.title,
                url = item.backdropUrl,
                corner = 9.dp,
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(16f / 9f)
                    .graphicsLayer { translationY = -2 * density * lift }
                    .focusRing(focused, radius = 9.dp, width = 2.5.dp)
                    .border(1.dp, MedusaColors.Line, ContinueShape),
                shape = ContinueShape,
            )
            ProgressLine(item.progress, MedusaColors.Accent, Modifier.fillMaxWidth().padding(top = 3.dp), height = 3.dp, track = MedusaColors.Line)
            Text(item.title, style = MedusaType.PosterTitle, maxLines = 1, modifier = Modifier.padding(top = 5.dp))
            Text(item.progressLabel, style = MedusaType.PosterSub, maxLines = 1)
        }
        Pill("✓ " + item.nextLabel, onClick = { onTick(item.id) }, height = 22.dp, textStyle = MedusaType.Small, modifier = Modifier.padding(top = 3.dp))
    }
}

private val ContinueShape = androidx.compose.foundation.shape.RoundedCornerShape(9.dp)

/** Spacer height between page sections. */
val SectionGap: Dp = Dimens.Gap26

/** Empty-state text (.empty). */
@Composable
fun EmptyNote(title: String, note: String, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxWidth().padding(vertical = 40.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(5.dp)) {
        Text(title, style = MedusaType.CardTitle)
        Text(note, style = MedusaType.Body)
    }
}
