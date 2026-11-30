package com.priyabrat.medusa.data.library

import android.app.Activity
import android.content.Context
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import com.google.android.gms.tasks.Task
import com.google.android.libraries.identity.googleid.GetGoogleIdOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.GoogleAuthProvider
import com.google.firebase.firestore.FirebaseFirestore
import com.priyabrat.medusa.R
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Separate Firebase sessions let several Google profiles coexist on the same TV. */
class FirebaseAccounts(
    private val context: Context,
    private val options: FirebaseOptions? = null,
    private val configureNewApp: (FirebaseApp) -> Unit = {},
) {
    data class Account(val uid: String, val name: String, val email: String?, val photoUrl: String?)

    private suspend fun <T> Task<T>.result(): T = suspendCancellableCoroutine { continuation ->
        addOnSuccessListener { if (continuation.isActive) continuation.resume(it) }
        addOnFailureListener { if (continuation.isActive) continuation.resumeWithException(it) }
        addOnCanceledListener { continuation.cancel() }
    }

    private fun app(name: String): FirebaseApp = synchronized(FirebaseAccounts::class.java) {
        FirebaseApp.getApps(context).firstOrNull { it.name == name }
            ?: FirebaseApp.initializeApp(context, options ?: FirebaseApp.getInstance().options, name).also(configureNewApp)
    }

    private fun accountApp(uid: String): FirebaseApp {
        require(uid.matches(Regex("[A-Za-z0-9_-]{1,128}")))
        return app("medusa-profile-$uid")
    }

    fun signedIn(uid: String): Boolean = FirebaseAuth.getInstance(accountApp(uid)).currentUser?.uid == uid

    fun firestore(uid: String, requireSignedIn: Boolean = true): FirebaseFirestore {
        val app = accountApp(uid)
        if (requireSignedIn) check(FirebaseAuth.getInstance(app).currentUser?.uid == uid) { "Please sign in again" }
        return FirebaseFirestore.getInstance(app)
    }

    suspend fun signIn(activity: Activity): Account {
        val option = GetGoogleIdOption.Builder()
            .setServerClientId(activity.getString(R.string.default_web_client_id))
            .setFilterByAuthorizedAccounts(false)
            .build()
        val response = CredentialManager.create(activity).getCredential(
            activity, GetCredentialRequest.Builder().addCredentialOption(option).build())
        val credential = response.credential
        check(credential is CustomCredential && credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL) {
            "No Google account was selected"
        }
        val google = GoogleIdTokenCredential.createFrom(credential.data)
        return signInWithGoogleToken(google.idToken, null, google.displayName)
    }

    suspend fun signInWithGoogleToken(idToken: String, accessToken: String?, fallbackName: String? = null): Account {
        require(idToken.isNotBlank())
        return signInMutex.withLock {
            // Reuse a signed-out app: deleting a FirebaseApp while the SDK has
            // background work can crash the process.
            val temporary = app("medusa-signin")
            try {
                val provider = GoogleAuthProvider.getCredential(idToken, accessToken)
                val first = FirebaseAuth.getInstance(temporary).signInWithCredential(provider).result().user
                val uid = checkNotNull(first).uid
                val user = checkNotNull(FirebaseAuth.getInstance(accountApp(uid)).signInWithCredential(provider).result().user)
                check(user.uid == uid)
                Account(uid, user.displayName ?: fallbackName ?: "Profile", user.email, user.photoUrl?.toString())
            } finally {
                FirebaseAuth.getInstance(temporary).signOut()
            }
        }
    }

    fun signOut(uid: String) {
        FirebaseAuth.getInstance(accountApp(uid)).signOut()
    }

    companion object {
        private val signInMutex = Mutex()
    }
}
