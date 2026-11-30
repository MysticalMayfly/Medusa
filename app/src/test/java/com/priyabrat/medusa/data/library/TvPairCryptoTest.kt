package com.priyabrat.medusa.data.library

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

class TvPairCryptoTest {
    @Test fun decryptsWebCryptoAesGcmOutput() {
        val challenge = TvPairCrypto.Challenge("A".repeat(43), "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8")
        assertArrayEquals("test-token".toByteArray(), TvPairCrypto.decrypt(challenge, "AAECAwQFBgcICQoL", "M2elb-iRrXDoL1iEOLoeprkpP3YKB1h-eMw"))
    }

    @Test fun decryptsOnlyForTheCorrectSessionAndKey() {
        val challenge = TvPairCrypto.create()
        val key = Base64.getUrlDecoder().decode(challenge.key)
        val iv = ByteArray(12) { it.toByte() }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv))
        cipher.updateAAD(challenge.id.toByteArray())
        val plain = "temporary Google credential".toByteArray()
        val encrypted = cipher.doFinal(plain)
        val encode = Base64.getUrlEncoder().withoutPadding()
        assertArrayEquals(plain, TvPairCrypto.decrypt(challenge, encode.encodeToString(iv), encode.encodeToString(encrypted)))
        assertThrows(Exception::class.java) {
            TvPairCrypto.decrypt(challenge.copy(id = TvPairCrypto.create().id), encode.encodeToString(iv), encode.encodeToString(encrypted))
        }
    }
}
