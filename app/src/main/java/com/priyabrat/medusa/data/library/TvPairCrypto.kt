package com.priyabrat.medusa.data.library

import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/** The QR holds a one-use AES key; Firestore only receives encrypted credentials. */
object TvPairCrypto {
    data class Challenge(val id: String, val key: String) {
        val url: String get() = "https://medusa-1e550.web.app/tv/#s=$id&k=$key"
        override fun toString(): String = "Challenge(id=$id, key=[redacted])"
    }

    fun create(): Challenge {
        val random = SecureRandom()
        val encoder = Base64.getUrlEncoder().withoutPadding()
        fun secret() = ByteArray(32).also { random.nextBytes(it) }.let(encoder::encodeToString)
        return Challenge(secret(), secret())
    }

    fun decrypt(challenge: Challenge, iv: String, ciphertext: String): ByteArray {
        require(challenge.id.matches(Regex("[A-Za-z0-9_-]{43}")))
        require(challenge.key.matches(Regex("[A-Za-z0-9_-]{43}")))
        require(iv.length <= 32 && ciphertext.length in 22..16384)
        val decoder = Base64.getUrlDecoder()
        val nonce = decoder.decode(iv)
        val key = decoder.decode(challenge.key)
        require(nonce.size == 12 && key.size == 32)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, nonce))
        cipher.updateAAD(challenge.id.toByteArray(Charsets.UTF_8))
        return cipher.doFinal(decoder.decode(ciphertext))
    }
}
