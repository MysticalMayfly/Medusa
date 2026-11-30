package com.priyabrat.medusa.data.library

import com.google.android.gms.tasks.Task
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.Source
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Sends one idempotent per-field change within an account-scoped transaction. */
class FirebaseMarks(private val uid: String, private val firestore: FirebaseFirestore) {
    init { require(uid.matches(Regex("[A-Za-z0-9_-]{1,128}"))) }

    private suspend fun <T> Task<T>.result(): T = suspendCancellableCoroutine { continuation ->
        addOnSuccessListener { if (continuation.isActive) continuation.resume(it) }
        addOnFailureListener { if (continuation.isActive) continuation.resumeWithException(it) }
        addOnCanceledListener { continuation.cancel() }
    }

    private val marks get() = firestore.collection("profiles").document(uid).collection("marks")

    suspend fun send(title: String, operation: MarkOperation) {
        val local = requireNotNull(PipelineId.toLocal(title))
        require(PipelineId.toRemote(local) == title)
        val ref = marks.document(title)
        firestore.runTransaction { tx ->
            val old = tx.get(ref).data ?: emptyMap()
            val updated = MarkMerge.apply(old, operation)
            if (updated != old) tx.set(ref, updated)
            null
        }.result()
    }

    suspend fun fetch(): Map<String, Map<String, Any?>> = marks.get(Source.SERVER).result().documents.associate { doc ->
        doc.id to checkNotNull(doc.data)
    }
}
