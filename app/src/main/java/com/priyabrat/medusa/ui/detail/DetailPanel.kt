package com.priyabrat.medusa.ui.detail

/** What the title page's buttons do (TitlePage.kt; the side panel that lived here was replaced in v1.3.31). */
class DetailActions(
    val onWatched: (String, Boolean) -> Unit,
    val onInterested: (String, Boolean) -> Unit,
)
