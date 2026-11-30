package com.priyabrat.medusa.data.library

import android.content.Context
import com.google.firebase.firestore.ListenerRegistration
import com.google.firebase.firestore.MetadataChanges
import java.util.concurrent.ConcurrentHashMap

/** Per-profile queues and a change listener; no periodic collection polling. */
class FirebaseProfileCoordinator(private val context: Context, private val accounts: FirebaseAccounts) {
    private data class Session(val remote: FirebaseMarks, val outbox: MarkOutbox)
    private val sessions = ConcurrentHashMap<String, Session>()
    private val staged = mutableMapOf<String, MutableList<QueuedMark>>()
    private val stageLock = Any()

    private fun session(uid: String): Session = sessions.computeIfAbsent(uid) {
        val remote = FirebaseMarks(uid, accounts.firestore(uid, requireSignedIn = false))
        Session(remote, MarkOutbox(context, uid, remote))
    }

    /** Stage before the visible state changes, so an incoming snapshot cannot erase a new tap. */
    fun stage(uid: String, item: QueuedMark) = synchronized(stageLock) {
        val old = staged[uid] ?: emptyList()
        staged[uid] = MarkOutboxMerge.enqueue(old, item).toMutableList()
    }

    suspend fun persistAndFlush(uid: String, item: QueuedMark) {
        val session = session(uid)
        session.outbox.enqueue(item)
        flush(uid)
    }

    suspend fun flush(uid: String) {
        val outbox = session(uid).outbox
        outbox.flush { sent ->
            synchronized(stageLock) { staged[uid]?.removeAll { it == sent } }
        }
    }

    suspend fun pending(uid: String): List<QueuedMark> {
        val saved = session(uid).outbox.pending()
        return synchronized(stageLock) {
            (staged[uid] ?: emptyList()).fold(saved) { list, item -> MarkOutboxMerge.enqueue(list, item) }
        }
    }

    suspend fun applySnapshot(uid: String, local: Changes, remote: Map<String, Map<String, Any?>>, save: (Changes) -> Unit) {
        val saved = session(uid).outbox.pending()
        synchronized(stageLock) {
            val pending = (staged[uid] ?: emptyList()).fold(saved) { list, item -> MarkOutboxMerge.enqueue(list, item) }
            save(FirebaseChanges.merge(local, remote, pending))
        }
    }

    fun signedIn(uid: String): Boolean = runCatching { accounts.signedIn(uid) }.getOrDefault(false)

    fun listen(uid: String, callback: (Map<String, Map<String, Any?>>) -> Unit): ListenerRegistration =
        accounts.firestore(uid).collection("profiles").document(uid).collection("marks")
            .addSnapshotListener(MetadataChanges.INCLUDE) { snapshot, error ->
                if (error != null || snapshot == null || snapshot.metadata.isFromCache) return@addSnapshotListener
                callback(snapshot.documents.associate { it.id to (it.data ?: emptyMap()) })
            }
}
