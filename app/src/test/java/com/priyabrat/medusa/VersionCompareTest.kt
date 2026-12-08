package com.priyabrat.medusa

import com.priyabrat.medusa.update.UpdateInfo
import com.priyabrat.medusa.update.Updater
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VersionCompareTest {
    private fun info(name: String, code: Long) = UpdateInfo(versionCode = code, versionName = name, apkUrl = "https://x/a.apk", sha256 = null, notes = null)

    @Test fun parsesVersions() {
        assertEquals(listOf(1, 3, 40), Updater.parts("1.3.40"))
        assertEquals(listOf(1, 3, 40), Updater.parts("v1.3.40"))
        assertEquals(listOf(1, 3, 0), Updater.parts("1.3"))
    }

    @Test fun comparesAsVersions() {
        assertTrue(Updater.isNewer(info("1.3.41", 1003041), "1.3.40", 1003040))
        assertTrue(Updater.isNewer(info("1.4.0", 1004000), "1.3.99", 1003099))
        assertFalse(Updater.isNewer(info("1.3.40", 1003040), "1.3.40", 1003040))
        assertFalse(Updater.isNewer(info("1.3.39", 1003039), "1.3.40", 1003040))
    }

    @Test fun oldBuildsNamed13UpdateToTheNewScheme() {
        // A TV on the build published as 1.3 with versionCode 39 sees 1.3.40.
        assertTrue(Updater.isNewer(info("1.3.40", 1003040), "1.3", 39))
    }
}
