package com.priyabrat.medusa.ui.components

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onPlaced

/**
 * Where a title page was opened from (v1.3.31): the window bounds of the card or carousel, so the page can grow out of
 * it, and the control that gets focus back when the page closes. Set just before the shell opens the page.
 */
object OpenOrigin {
    var rect: Rect? = null
    var restore: FocusRequester? = null

    fun set(rect: Rect?, restore: FocusRequester?) {
        this.rect = rect
        this.restore = restore
    }
}

/** A control's place on screen and its focus requester, remembered without recomposing on every move. */
class OpenSource {
    // Live coordinates, read only when opening: no work per scroll frame.
    var coords: androidx.compose.ui.layout.LayoutCoordinates? = null
    val focus = FocusRequester()

    /** Records this source, then opens [id]. */
    fun open(id: String, onOpen: (String) -> Unit) {
        OpenOrigin.set(coords?.takeIf { it.isAttached }?.boundsInWindow(), focus)
        onOpen(id)
    }
}

@Composable
fun rememberOpenSource(): OpenSource = remember { OpenSource() }

/** Tracks the element's window bounds into [source] and lets it take focus back. */
fun Modifier.openSource(source: OpenSource): Modifier =
    onPlaced { source.coords = it }.focusRequester(source.focus)

/** [openSource] for call sites that build modifiers with then(). */
fun openSourceOf(source: OpenSource): Modifier = Modifier.openSource(source)
