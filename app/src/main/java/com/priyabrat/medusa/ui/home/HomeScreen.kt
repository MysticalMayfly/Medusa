package com.priyabrat.medusa.ui.home

import com.priyabrat.medusa.ui.components.rememberFocusable

import com.priyabrat.medusa.ui.components.tvClick

import com.priyabrat.medusa.ui.components.focusRing

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.Text
import com.priyabrat.medusa.ui.components.ContinueCard
import com.priyabrat.medusa.ui.components.HeroActions
import com.priyabrat.medusa.ui.components.HeroCarousel
import com.priyabrat.medusa.ui.components.Monogram
import com.priyabrat.medusa.ui.components.ProgressLine
import com.priyabrat.medusa.ui.components.SectionGap
import com.priyabrat.medusa.ui.components.CenterShelves
import com.priyabrat.medusa.ui.components.ShelfHeader
import com.priyabrat.medusa.ui.components.ShelfRow
import com.priyabrat.medusa.ui.components.rise
import com.priyabrat.medusa.ui.model.HomeUiState
import com.priyabrat.medusa.ui.model.PlatformProgress
import com.priyabrat.medusa.ui.theme.Dimens
import com.priyabrat.medusa.ui.theme.MedusaColors
import com.priyabrat.medusa.ui.theme.MedusaType
import com.priyabrat.medusa.ui.theme.Motion
import com.priyabrat.medusa.ui.theme.Shapes

class HomeActions(
    val hero: HeroActions,
    val onOpen: (String) -> Unit,
    val onTickEpisode: (String) -> Unit,
    val onSeeAll: (String) -> Unit,
    /** A service tile in the progress section: opens that service's titles. */
    val onPlatform: (String) -> Unit = {},
)

/**
 * Home (tonight.js): the carousel under the header, Continue watching and the shelves.
 * The watch-progress section was removed (Prince, 2026-12-08).
 */
@Composable
fun HomeScreen(
    state: HomeUiState,
    actions: HomeActions,
    header: @Composable () -> Unit,
    heroEntry: FocusRequester? = null,
    listState: androidx.compose.foundation.lazy.LazyListState = androidx.compose.foundation.lazy.rememberLazyListState(),
) {
    CenterShelves(listState) { centering ->
    LazyColumn(
        Modifier.fillMaxWidth().then(centering),
        state = listState,
        contentPadding = PaddingValues(bottom = Dimens.SafeBottom),
        verticalArrangement = Arrangement.spacedBy(SectionGap),
    ) {
        item("hero") {
            Box {
                HeroCarousel(state.picks, actions.hero, entry = heroEntry)
                header()
            }
        }
        if (state.continueWatching.isNotEmpty()) {
            item("continue") {
                Column(Modifier.rise()) {
                    ShelfHeader(state.continueTitle, Modifier.padding(horizontal = Dimens.SafeH), count = state.continueWatching.size)
                    LazyRow(
                        contentPadding = PaddingValues(start = Dimens.SafeH, end = Dimens.SafeH, top = 12.dp, bottom = 6.dp),
                        horizontalArrangement = Arrangement.spacedBy(Dimens.Gap14),
                    ) {
                        items(state.continueWatching, key = { it.id }) { ContinueCard(it, actions.onOpen, actions.onTickEpisode) }
                    }
                }
            }
        }
        // contentType lets a shelf scrolled off screen be reused for the next one instead of rebuilt.
        items(state.shelves, key = { it.id }, contentType = { "shelf" }) { shelf ->
            ShelfRow(
                shelf,
                actions.onOpen,
                Modifier.rise(),
            )
        }
    }
    }
}
