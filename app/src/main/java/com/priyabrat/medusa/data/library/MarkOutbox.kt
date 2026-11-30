package com.priyabrat.medusa.data.library

import android.content.Context
import android.util.AtomicFile
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException

/** Durable account-specific changes; a network error leaves every unsent entry in place. */
class MarkOutbox(context: Context, uid: String, private val remote: FirebaseMarks) {
    init { require(uid.matches(Regex("[A-Za-z0-9_-]{1,128}"))) }
    private val file = AtomicFile(File(context.filesDir, "firebase-outbox-$uid.json"))
    private val queueLock = Mutex()
    private val flushLock = Mutex()

    private fun unwrap(value: Any?): Any? = when (value) {
        JSONObject.NULL -> null
        is JSONObject -> value.keys().asSequence().associateWith { unwrap(value.get(it)) }
        is JSONArray -> (0 until value.length()).map { unwrap(value.get(it)) }
        else -> value
    }

    private fun read(): List<QueuedMark> {
        val stream = try { file.openRead() } catch (error: FileNotFoundException) {
            if (file.baseFile.exists() || File(file.baseFile.path + ".bak").exists()) throw error
            return emptyList()
        }
        val array = JSONArray(stream.bufferedReader().use { it.readText() })
        return (0 until array.length()).map { i ->
            val item = array.getJSONObject(i)
            QueuedMark(item.getString("title"), MarkOperation(item.getString("field"), unwrap(item.get("value")),
                if (item.isNull("watched_at")) null else item.getString("watched_at"),
                item.getString("changed_at"), item.getString("operation_id")))
        }
    }

    private fun write(items: List<QueuedMark>) {
        val array = JSONArray()
        items.forEach { (title, op) ->
            array.put(JSONObject().put("title", title).put("field", op.field)
                .put("value", JSONObject.wrap(op.value) ?: JSONObject.NULL)
                .put("watched_at", op.watchedAt ?: JSONObject.NULL)
                .put("changed_at", op.changedAt).put("operation_id", op.operationId))
        }
        val stream = file.startWrite()
        try {
            stream.write(array.toString().toByteArray(Charsets.UTF_8))
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
    }

    suspend fun enqueue(mark: QueuedMark) = withContext(Dispatchers.IO) {
        queueLock.withLock { write(MarkOutboxMerge.enqueue(read(), mark)) }
    }

    suspend fun flush(onSent: (QueuedMark) -> Unit = {}) = withContext(Dispatchers.IO) { flushLock.withLock {
        while (true) {
            val item = queueLock.withLock { read().firstOrNull() } ?: break
            remote.send(item.title, item.operation)
            queueLock.withLock { write(read().filterNot { it == item }) }
            onSent(item)
        }
    } }

    suspend fun pending(): List<QueuedMark> = withContext(Dispatchers.IO) { queueLock.withLock { read() } }
}
