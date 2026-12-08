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
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.lazy.LazyListPrefetchStrategy
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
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
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.foundation.gestures.animateScrollBy
import androidx.compose.foundation.gestures.ScrollableState
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.IntState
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
import androidx.compose.ui.zIndex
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
    sizePx: androidx.compose.ui.unit.IntSize? = null,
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
            // A known [sizePx] lets a picture already in memory show on the very first frame, not one frame later.
            val request = androidx.compose.runtime.remember(url, px, sizePx) {
                coil3.request.ImageRequest.Builder(context).data(url).apply {
                    if (px > 0f) transformations(coil3.transform.RoundedCornersTransformation(px))
                    if (sizePx != null) size(sizePx.width, sizePx.height)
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
 * A sideways-scrolling row of titles (.tn-row), Netflix / Prime Video style (v1.3.31): bigger posters, about six across,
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
    // The row loops (Prince, 2026-12-06): right from the last title comes back to the first, left from the first goes
    // to the last. The row is the titles repeated many times over, resting on a copy of the first title in the middle.
    val n = shelf.items.size
    val count = if (n > 1) n * LoopCopies else n
    val home = if (n > 1) n * (LoopCopies / 2) else 0
    val rowState = rememberLazyListState(
        initialFirstVisibleItemIndex = home,
        prefetchStrategy = remember { LazyListPrefetchStrategy(nestedPrefetchItemCount = CardsPerScreen) },
    )
    val first = remember { FocusRequester() }
    val scope = rememberCoroutineScope()
    // Up and down: the page centres this shelf (heading, frame and details) on the screen when focus enters it.
    val centering = LocalShelfCentering.current
    val token = remember { Any() }
    val placed = remember { arrayOfNulls<LayoutCoordinates>(1) }
    // The direction of the last move along this row, for the slide: +1 right, -1 left, 0 on entering the row.
    val moved = remember { mutableIntStateOf(0) }
    var lastFocused by remember { mutableIntStateOf(-1) }
    // The posters beside the frame slide along with it (Prince, 2026-12-06). Each move re-lays the row one poster
    // over at once; [shift] (in poster slots) starts them where they were and runs to 0 with the frame's own slide.
    // Pressed again mid-slide, it carries on from where the posters are, so they never jump.
    var shift by remember { mutableFloatStateOf(0f) }
    var shiftJob by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }
    val slotPx = with(LocalDensity.current) { (Dimens.ShelfCardW + Dimens.Gap16).toPx() }
    Column(
        modifier
            .fillMaxWidth()
            .onPlaced { placed[0] = it }
            .onFocusChanged {
                val c = centering ?: return@onFocusChanged
                if (it.hasFocus) {
                    if (c.owner === token) return@onFocusChanged
                    c.owner = token
                    // Two frames: the row grows by its details first, then it is measured and centred.
                    scope.launch { withFrameNanos { }; withFrameNanos { }; c.center(placed[0]) }
                } else if (c.owner === token) c.owner = null
            },
    ) {
        ShelfHeader(
            shelf.title,
            Modifier.padding(horizontal = Dimens.SafeH),
            count = shelf.count,
            dotArgb = shelf.dotArgb,
        )
        // The focused title always sits in the first slot, from the very frame it takes focus: the row is pinned to it
        // (requestScrollToItem) instead of scrolling there afterwards, so the highlight never moves.
        var rowFocused by remember { mutableStateOf(false) }
        CompositionLocalProvider(LocalBringIntoViewSpec provides PinnedRow) {
        LazyRow(
            modifier = Modifier
                .fillMaxWidth()
                .onFocusChanged {
                    rowFocused = it.hasFocus
                    if (!it.hasFocus) lastFocused = -1
                    if (!it.hasFocus && (rowState.firstVisibleItemIndex != home || rowState.firstVisibleItemScrollOffset > 0)) scope.launch { rowState.scrollToItem(home) }
                }
                .focusProperties { onEnter = { if (shelf.items.isNotEmpty()) first.requestFocus() } },
            state = rowState,
            // The heading sits the standard gap above the posters; on the focused row that gap is kept above the focus ring
            // instead, so the ring does not eat into it (Prince, 2026-12-06).
            contentPadding = PaddingValues(start = Dimens.SafeH, end = Dimens.SafeH, top = ShelfHeadGap + if (rowFocused) RingRoom else 0.dp, bottom = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(Dimens.Gap16),
        ) {
            items(count, key = { it }, contentType = { "card" }) { i ->
                val card = shelf.items[i % n]
                // The titles next to the focused one (or the first, before the row has focus) keep their backdrop
                // loaded out of sight, so it is on screen from the very frame the title reaches the frame.
                // Three ahead, so pressing quickly still finds each picture ready.
                val isFocusedItem by remember(i) { derivedStateOf { i == lastFocused } }
                val near by remember(i) { derivedStateOf { if (lastFocused < 0) i - home in 0..1 else i - lastFocused in -1..3 } }
                ShelfCard(
                    card,
                    onOpen,
                    (if (i == home) Modifier.focusRequester(first) else Modifier)
                        .onFocusChanged {
                            if (it.hasFocus) {
                                moved.intValue = if (lastFocused < 0) 0 else (i - lastFocused).coerceIn(-1, 1)
                                lastFocused = i
                                rowState.requestScrollToItem(i)
                                if (moved.intValue != 0) {
                                    shift += moved.intValue
                                    shiftJob?.cancel()
                                    shiftJob = scope.launch {
                                        androidx.compose.animation.core.animate(shift, 0f, animationSpec = tween(SlideMs, easing = androidx.compose.animation.core.FastOutSlowInEasing)) { v, _ -> shift = v }
                                    }
                                } else {
                                    shiftJob?.cancel(); shift = 0f
                                }
                            }
                        }
                        // The frame stays put and above the sliding posters, which pass behind it.
                        .zIndex(if (isFocusedItem) 1f else 0f)
                        .graphicsLayer { if (i != lastFocused) translationX = shift * slotPx },
                    moved,
                    near,
                    prevUrl = if (n > 1 && i > 0) shelf.items[Math.floorMod(i - 1, n)].let { it.backdropUrl ?: it.posterUrl } else null,
                    nextUrl = if (n > 1 && i + 1 < count) shelf.items[(i + 1) % n].let { it.backdropUrl ?: it.posterUrl } else null,
                    rowShift = { shift },
                )
            }
        }
        }
    }
}

/**
 * Centres the focused shelf on the page: its heading, frame and details together, with even space above and below
 * (Prince, 2026-12-06). While a shelf has focus, the page's own bring-into-view scroll is off and [center] scrolls
 * instead; elsewhere on the page (carousel, tabs) the usual scrolling applies.
 */
class ShelfCentering(private val scroll: ScrollableState) {
    var owner: Any? = null
    var viewport: LayoutCoordinates? = null

    suspend fun center(row: LayoutCoordinates?) {
        val v = viewport ?: return
        if (row == null || !row.isAttached || !v.isAttached) return
        val top = v.localPositionOf(row, Offset.Zero).y
        val delta = top - (v.size.height - row.size.height) / 2f
        if (kotlin.math.abs(delta) > 1f) scroll.animateScrollBy(delta, tween(ShelfCenterMs, easing = Motion.Ease))
    }
}

val LocalShelfCentering = staticCompositionLocalOf<ShelfCentering?> { null }

/** Wraps a page's scrolling column so the shelves in it centre themselves; pass the given modifier to the column. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CenterShelves(scroll: ScrollableState, content: @Composable (Modifier) -> Unit) {
    val c = remember(scroll) { ShelfCentering(scroll) }
    val outer = LocalBringIntoViewSpec.current
    val spec = remember(c, outer) {
        object : BringIntoViewSpec {
            @Suppress("DEPRECATION")
            override val scrollAnimationSpec get() = outer.scrollAnimationSpec
            override fun calculateScrollDistance(offset: Float, size: Float, containerSize: Float) =
                if (c.owner != null) 0f else outer.calculateScrollDistance(offset, size, containerSize)
        }
    }
    CompositionLocalProvider(LocalBringIntoViewSpec provides spec, LocalShelfCentering provides c) {
        content(Modifier.onPlaced { c.viewport = it })
    }
}

private const val ShelfCenterMs = 320

/** A row never scrolls by itself to show the focused title: [ShelfRow] pins the focused title to the first slot. */
@OptIn(ExperimentalFoundationApi::class)
private val PinnedRow = object : BringIntoViewSpec {
    override fun calculateScrollDistance(offset: Float, size: Float, containerSize: Float) = 0f
}

/**
 * A title on a shelf (v1.3.31). At rest: a 2:3 poster. Focused: it turns into a rounded 16:9 card of the same height,
 * showing the backdrop, and after [PreviewDelayMs] of resting on it the trailer plays in it (quick
 * scrolling never loads a video). Its title, year and length, ratings and synopsis show under it.
 * OK opens the title page, which grows out of this card and keeps the trailer playing.
 *
 * Speed: the width and fades are read in layout and drawing only, so focusing a card never rebuilds the row.
 */
@Composable
fun ShelfCard(
    card: TitleCard,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    moved: IntState? = null,
    near: Boolean = false,
    prevUrl: String? = null,
    nextUrl: String? = null,
    rowShift: () -> Float = { 0f },
) {
    val f = rememberFocusable()
    val focused = f.focused.value
    val src = rememberOpenSource()
    val open = remember { androidx.compose.animation.core.Animatable(0f) }
    // The picture's slide (not the details'): [slide] runs 1 -> 0. It is set to its start in the focus event itself,
    // so the very first frame already shows the start of the slide; started from an effect, the first frame showed
    // the end position and then jumped back, which looked like a bounce.
    var slide by remember { mutableFloatStateOf(0f) }
    var had by remember { mutableStateOf(false) }
    // +1 when focus came from the left (pressing right), -1 from the right, 0 on entering the row. Read while drawing.
    fun dir() = (moved?.intValue ?: 0).toFloat()
    // Moving along the row, the picture runs on the row's own slide, so it moves in step with the posters from the
    // same frame (its own effect started a few frames late). On entering the row it runs on [slide].
    fun sl() = if (dir() != 0f) kotlin.math.abs(rowShift()).coerceAtMost(1f) else slide
    LaunchedEffect(focused) {
        if (focused && slide > 0f) {
            launch {
                androidx.compose.animation.core.animate(slide, 0f, animationSpec = tween(SlideMs, easing = androidx.compose.animation.core.FastOutSlowInEasing)) { v, _ -> slide = v }
            }
        }
        open.animateTo(if (focused) 1f else 0f, tween(Motion.CardOpenMs, easing = Motion.Ease))
    }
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
    val cardH = Dimens.ShelfRowH
    val detailsH = Dimens.ShelfDetailsH
    Box(
        // The focused frame is the open size from its first frame, with no grow, so the frame in the first slot never
        // changes size or place as focus moves along the row (Prince, 2026-12-06); only what is inside it changes.
        // Taller by the details under it, so only the focused row grows. Read in layout only.
        modifier.layout { m, c ->
            val on = f.focused.value
            val w = (if (on) maxW else minW).roundToPx()
            val h = (if (on) cardH + detailsH else cardH).roundToPx()
            val p = m.measure(c.copy(minWidth = w, maxWidth = w, minHeight = h, maxHeight = h))
            layout(w, h) { p.place(0, 0) }
        },
    ) {
        // While the posters slide, this title's poster carries on from where it stood in the row into the frame,
        // passing behind it, so it does not vanish from the row the moment it takes focus (Prince, 2026-12-06).
        if (focused) {
            ArtPlaceholder(
                card.title,
                url = card.posterUrl,
                modifier = Modifier
                    .size(minW, cardH)
                    .graphicsLayer {
                        val s = rowShift()
                        val slot = (minW + Dimens.Gap16).toPx()
                        alpha = if (s != 0f) 1f else 0f
                        // Moving right it comes from the first poster after the frame, moving left from the one before.
                        translationX = if (s > 0f) (maxW - minW).toPx() + s * slot else s * slot
                        shape = CardShape; clip = true
                    },
            )
        }
        Box(
            Modifier
                .fillMaxWidth()
                .height(cardH)
                .focusRing(focused, radius = 12.dp, width = 2.5.dp)
                .graphicsLayer {
                    shape = CardShape
                    clip = true
                    shadowElevation = 16.dp.toPx() * open.value
                }
                .background(MedusaColors.Raised)
                .openSource(src)
                .onFocusChanged { if (it.hasFocus && !had) slide = 1f; had = it.hasFocus }
            .tvClick(f) { src.open(card.id, onOpen) },
        ) {
            // Moving along the row, the old picture morphs into the new one as the new one slides slightly into
            // place from the side focus came from; the blend and the slide finish together (Prince, 2026-12-06).
            // The old picture drifts the same small way, so the two stay lined up while they blend. Never from
            // black: the old picture is underneath until the new one fully covers it. The details do not move.
            // [slide] runs 1 -> 0 and starts in the focus event itself, so the first frame already shows the start.
            // Every picture involved is loaded out of sight beforehand (near the focused title).
            if (focused || near) {
                // Underneath: the title leaving the frame, the one before when moving right, after when moving left.
                // Hidden ones (alpha 0) are not drawn, so with software pictures they take no graphics memory.
                listOf(prevUrl to 1f, nextUrl to -1f).forEach { (url, side) ->
                    if (url != null) {
                        ArtPlaceholder(
                            null,
                            url = url,
                            sizePx = rememberFramePx(),
                            modifier = Modifier
                                .slideRoom()
                                .graphicsLayer {
                                    alpha = if (focused && dir() == side && sl() > 0f) 1f else 0f
                                    translationX = dir() * (sl() - 1f) * SlideDp.toPx()
                                    compositingStrategy = CompositingStrategy.ModulateAlpha
                                },
                        )
                    }
                }
            }
            ArtPlaceholder(
                card.title,
                url = card.posterUrl,
                modifier = Modifier
                    .fillMaxSize()
                    .graphicsLayer {
                        // Focused, the poster sits under the backdrop and moves with it, in case the backdrop is late.
                        // While moving along the row it stays hidden when there is a backdrop: half see-through under
                        // the half see-through backdrop, it showed through as a second picture during the blend.
                        if (focused) {
                            alpha = if (dir() == 0f) 1f else if (card.backdropUrl != null) 0f else blendIn(sl())
                            translationX = dir() * sl() * SlideDp.toPx()
                        } else {
                            alpha = if (card.watched) 0.4f else 1f
                        }
                        compositingStrategy = CompositingStrategy.ModulateAlpha
                    },
            )
            if (focused || near) {
                ArtPlaceholder(
                    card.title,
                    url = card.backdropUrl ?: card.posterUrl,
                    sizePx = rememberFramePx(),
                    modifier = Modifier
                        .slideRoom()
                        .graphicsLayer {
                            alpha = if (!focused) 0f else if (dir() != 0f) blendIn(sl()) else 1f
                            translationX = dir() * sl() * SlideDp.toPx()
                            // Faded while drawing, not through an off-screen copy per picture (graphics memory).
                            compositingStrategy = CompositingStrategy.ModulateAlpha
                        },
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
        // Details under the focused card, below the row's posters.
        // The same standard gap below the focus ring as between a heading and its posters (Prince, 2026-12-06).
        Box(Modifier.align(Alignment.BottomStart).fillMaxWidth().height(detailsH).padding(top = RingRoom + ShelfHeadGap)) {
            if (focused) {
                Column(
                    // The details fade in over the slide, finishing with it (Prince, 2026-12-06).
                    Modifier.graphicsLayer { alpha = 1f - sl(); compositingStrategy = CompositingStrategy.ModulateAlpha },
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

/** The focused frame's size in pixels: backdrops are loaded ahead and shown at exactly this size. */
@Composable
private fun rememberFramePx(): androidx.compose.ui.unit.IntSize {
    val d = LocalDensity.current
    return remember(d) { with(d) { androidx.compose.ui.unit.IntSize((Dimens.ShelfCardOpenW + SlideDp * 2).roundToPx(), Dimens.ShelfRowH.roundToPx()) } }
}

/**
 * A sliding picture is drawn [SlideDp] wider than the frame on each side, so when it slides the frame shows more of
 * the picture instead of the picture's own edge cutting across it (Prince, 2026-12-06).
 */
private fun Modifier.slideRoom() = fillMaxHeight().requiredWidth(Dimens.ShelfCardOpenW + SlideDp * 2)

/** How far the pictures drift while the old one morphs into the new one: very slight. */
private val SlideDp = 10.dp

/** The standard gap between a shelf's heading and its posters. */
private val ShelfHeadGap = 10.dp

/** How far the focus ring reaches outside the card. */
private val RingRoom = Dimens.RingOffset + Dimens.RingWidth

/** How long the morph and slide take. */
private const val SlideMs = 380

/** The new picture covers the old one in the first part of the slide, so the old one does not linger (Prince). */
private const val BlendShare = 0.6f

/** The new picture's opacity for a slide position: fully opaque once [BlendShare] of the slide has run. */
private fun blendIn(slide: Float) = ((1f - slide) / BlendShare).coerceAtMost(1f)

/** How long a card must keep focus before its trailer starts loading. */
private const val PreviewDelayMs = 2_000L

/** How many copies of a shelf's titles make up its looping row: far more than anyone will scroll through. */
private const val LoopCopies = 1000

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
