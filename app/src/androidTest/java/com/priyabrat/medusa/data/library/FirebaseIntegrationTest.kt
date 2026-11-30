package com.priyabrat.medusa.data.library

import android.content.Context
import android.content.ContextWrapper
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.google.android.gms.tasks.Tasks
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.firestore.FieldValue
import com.google.firebase.firestore.FirebaseFirestore
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.Base64
import java.util.UUID
import java.io.File
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

@RunWith(AndroidJUnit4::class)
class FirebaseIntegrationTest {
    private val context: Context = ApplicationProvider.getApplicationContext()
    private val options = FirebaseOptions.Builder().setProjectId("demo-medusa")
        .setApplicationId("1:1234567890:android:abcdef").setApiKey("fake-api-key").build()
    private fun configure(app: FirebaseApp) {
        FirebaseAuth.getInstance(app).useEmulator("10.0.2.2", 19099)
        FirebaseFirestore.getInstance(app).useEmulator("10.0.2.2", 18080)
    }
    private fun accounts() = FirebaseAccounts(context, options, ::configure)
    private fun mockToken(subject: String) = """{"sub":"$subject","email":"$subject@example.test","email_verified":true}"""

    @Test fun encryptedTvPairSignsIntoTheSameProfile() = runBlocking {
        val phone = accounts()
        val original = phone.signInWithGoogleToken(mockToken("tvtest"), null)
        val unauthApp = FirebaseApp.initializeApp(context, options, "public-${UUID.randomUUID()}")
        configure(unauthApp)
        val tv = accounts()
        val pairing = FirebaseTvPairing(tv, FirebaseFirestore.getInstance(unauthApp), FirebaseAuth.getInstance(unauthApp))
        val challenge = pairing.start()
        val key = Base64.getUrlDecoder().decode(challenge.crypto.key)
        val iv = ByteArray(12) { it.toByte() }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv))
        cipher.updateAAD(challenge.crypto.id.toByteArray())
        val body = JSONObject().put("idToken", mockToken("tvtest")).put("accessToken", JSONObject.NULL).toString().toByteArray()
        val encrypted = cipher.doFinal(body)
        val encode = Base64.getUrlEncoder().withoutPadding()
        val doc = phone.firestore(original.uid).collection("tv_pairs").document(challenge.crypto.id)
        Tasks.await(doc.set(mapOf("owner_uid" to original.uid, "iv" to encode.encodeToString(iv),
            "ciphertext" to encode.encodeToString(encrypted), "created_at" to FieldValue.serverTimestamp())))
        val result = pairing.finish(challenge)
        assertEquals(original.uid, result.uid)
        assertTrue(tv.signedIn(result.uid))
    }

    @Test fun profileMarksAndCatalogueWorkAgainstAuthenticatedEmulator() = runBlocking {
        val accounts = accounts()
        val account = accounts.signInWithGoogleToken(mockToken("marktest"), null)
        val remote = FirebaseMarks(account.uid, accounts.firestore(account.uid))
        val pending = QueuedMark("MS000001", MarkOperation("watched", true, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "op1"))
        MarkOutbox(context, account.uid, remote).enqueue(pending)
        val reopened = MarkOutbox(context, account.uid, remote)
        assertEquals(listOf(pending), reopened.pending())
        reopened.flush()
        assertTrue(reopened.pending().isEmpty())
        remote.send("MS000001", MarkOperation("interested", true, null, "2026-01-02T00:00:00Z", "op2"))
        val state = remote.fetch().getValue("MS000001")
        assertEquals(true, state["watched"])
        assertEquals(true, state["interested"])
        context.deleteFile("pipeline-catalogue.json")
        context.deleteFile("pipeline-catalogue.json.bak")
        val catalogue = FirebaseCatalogue(context, accounts.firestore(account.uid)).refresh()
        assertTrue(catalogue.records.containsKey("MD000001"))
        assertTrue(catalogue.records.containsKey("MS000001"))
    }

    @Test fun verifiesProgressWrittenByTheMacClient() = runBlocking {
        val accounts = accounts()
        val account = accounts.signInWithGoogleToken(mockToken("marktest"), null)
        val state = FirebaseMarks(account.uid, accounts.firestore(account.uid)).fetch().getValue("MS000001")
        assertEquals(2L, (state["progress"] as Map<*, *>)["episode"])
        val catalogue = FirebaseCatalogue(context, accounts.firestore(account.uid)).refresh()
        assertEquals(2L, catalogue.revision)
        assertEquals("Updated film", catalogue.records.getValue("MD000001")["title"])
        assertTrue(!catalogue.records.containsKey("MS000001"))
    }

    @Test fun interruptedOutboxWriteRestoresItsBackup() = runBlocking {
        val accounts = accounts()
        val uid = "backupuser"
        val base = File(context.filesDir, "firebase-outbox-$uid.json")
        base.delete()
        File(base.path + ".bak").writeText("""[{"title":"MD000001","field":"watched","value":true,"watched_at":null,"changed_at":"2026-01-01T00:00:00Z","operation_id":"op"}]""")
        val outbox = MarkOutbox(context, uid, FirebaseMarks(uid, accounts.firestore(uid, requireSignedIn = false)))
        assertEquals(1, outbox.pending().size)
        base.delete()
        Unit
    }

    @Test fun interruptedCatalogueWriteRestoresItsBackup() = runBlocking {
        val folder = File(context.cacheDir, "catalogue-test-${UUID.randomUUID()}").apply { mkdirs() }
        val isolated = object : ContextWrapper(context) { override fun getFilesDir(): File = folder }
        File(folder, "pipeline-catalogue.json.bak").writeText("""{"revision":7,"records":{"MD000001":{"title":"Saved"}}}""")
        val accounts = accounts()
        val source = FirebaseCatalogue(isolated, accounts.firestore("backupuser", requireSignedIn = false))
        assertEquals(7L, source.cached().revision)
        folder.deleteRecursively()
        Unit
    }

    @Test fun interruptedProfileCacheWriteRestoresItsBackup() {
        val folder = File(context.cacheDir, "profile-test-${UUID.randomUUID()}").apply { mkdirs() }
        val isolated = object : ContextWrapper(context) { override fun getFilesDir(): File = folder }
        val store = LibraryStore(isolated, firebase = true)
        File(folder, "firebase-v1/changes-user1.json.bak").writeText("""{"watched":{"2":true}}""")
        assertEquals(true, store.loadChanges("user1").watched[2])
        folder.deleteRecursively()
    }
}
