package com.priyabrat.medusa.data.library

import android.os.SystemClock
import com.google.android.gms.tasks.Task
import com.google.firebase.firestore.FirebaseFirestore
import com.google.firebase.firestore.FirebaseFirestoreException
import com.google.firebase.firestore.Source
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.delay
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Polls only while a user is completing the short-lived QR sign-in. */
class FirebaseTvPairing(private val accounts: FirebaseAccounts, private val publicStore: FirebaseFirestore,
                        private val pairingAuth: FirebaseAuth = FirebaseAuth.getInstance()) {
    data class Challenge(val crypto: TvPairCrypto.Challenge, val expiresAt: Long) {
        val url get() = crypto.url
    }

    private suspend fun <T> Task<T>.result(): T = suspendCancellableCoroutine { continuation ->
        addOnSuccessListener { if (continuation.isActive) continuation.resume(it) }
        addOnFailureListener { if (continuation.isActive) continuation.resumeWithException(it) }
        addOnCanceledListener { continuation.cancel() }
    }

    suspend fun start(): Challenge {
        val request = pairingAuth.signInAnonymously()
        try {
            val user = request.result().user
            check(user != null && user.isAnonymous) { "Could not start TV sign-in" }
            return Challenge(TvPairCrypto.create(), SystemClock.elapsedRealtime() + 300_000)
        } catch (cancelled: CancellationException) {
            // The underlying Firebase task may finish after the coroutine was cancelled.
            request.addOnSuccessListener { result ->
                result.user?.takeIf { it.isAnonymous }?.let { user ->
                    user.delete().addOnCompleteListener {
                        if (it.isSuccessful && pairingAuth.currentUser?.uid == user.uid) pairingAuth.signOut()
                    }
                }
            }
            throw cancelled
        }
    }

    suspend fun finish(challenge: Challenge): FirebaseAccounts.Account {
        val reference = publicStore.collection("tv_pairs").document(challenge.crypto.id)
        try {
          while (SystemClock.elapsedRealtime() < challenge.expiresAt) {
            delay(2500)
            val doc = try {
                reference.get(Source.SERVER).result()
            } catch (e: FirebaseFirestoreException) {
                if (e.code in setOf(FirebaseFirestoreException.Code.UNAVAILABLE, FirebaseFirestoreException.Code.DEADLINE_EXCEEDED)) continue
                throw e
            }
            if (!doc.exists()) continue
            val iv = checkNotNull(doc.getString("iv"))
            val ciphertext = checkNotNull(doc.getString("ciphertext"))
            val owner = checkNotNull(doc.getString("owner_uid"))
            val json = JSONObject(String(TvPairCrypto.decrypt(challenge.crypto, iv, ciphertext), Charsets.UTF_8))
            val access = if (json.isNull("accessToken")) null else json.getString("accessToken")
            val account = accounts.signInWithGoogleToken(json.getString("idToken"), access)
            if (account.uid != owner) {
                accounts.signOut(account.uid)
                error("Sign-in did not match the Google account")
            }
            // Cleanup is best effort: the credential was encrypted and the QR is single-use.
            runCatching { accounts.firestore(account.uid).collection("tv_pairs").document(challenge.crypto.id).delete().result() }
              return account
          }
          error("This sign-in code expired. Please try again.")
        } finally {
            // Reuse the temporary account after an offline deletion failure;
            // this avoids creating a new anonymous account on every retry.
            withContext(NonCancellable) {
                val user = pairingAuth.currentUser?.takeIf { it.isAnonymous }
                if (user != null) {
                    val deleted = withTimeoutOrNull(5000) { runCatching { user.delete().result() }.isSuccess } ?: false
                    if (deleted && pairingAuth.currentUser?.uid == user.uid) pairingAuth.signOut()
                }
            }
        }
    }
}
