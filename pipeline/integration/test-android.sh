#!/bin/bash
set -euo pipefail
node seed-android.cjs
ADB="${ANDROID_HOME:?Set ANDROID_HOME}/platform-tools/adb"
PROJECT="${MEDUSA_ANDROID_PROJECT:-$(cd ../.. && pwd)}"
"$ADB" -s emulator-5554 install -r "$PROJECT/app/build/outputs/apk/debug/app-debug.apk"
"$ADB" -s emulator-5554 install -r "$PROJECT/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk"
RESULT=$("$ADB" -s emulator-5554 shell am instrument -w -e class 'com.priyabrat.medusa.data.library.FirebaseIntegrationTest#encryptedTvPairSignsIntoTheSameProfile,com.priyabrat.medusa.data.library.FirebaseIntegrationTest#profileMarksAndCatalogueWorkAgainstAuthenticatedEmulator,com.priyabrat.medusa.data.library.FirebaseIntegrationTest#interruptedOutboxWriteRestoresItsBackup,com.priyabrat.medusa.data.library.FirebaseIntegrationTest#interruptedCatalogueWriteRestoresItsBackup,com.priyabrat.medusa.data.library.FirebaseIntegrationTest#interruptedProfileCacheWriteRestoresItsBackup' com.priyabrat.medusa.test/androidx.test.runner.AndroidJUnitRunner)
printf '%s\n' "$RESULT"
if [[ "$RESULT" != *'OK (5 tests)'* || "$RESULT" == *'Process crashed'* || "$RESULT" == *'FAILURES!!!'* ]]; then exit 1; fi
MEDUSA_TEST_SUBJECT=marktest MEDUSA_TEST_TITLE=MS000001 node cross-client.cjs
node seed-delta.cjs
RESULT=$("$ADB" -s emulator-5554 shell am instrument -w -e class 'com.priyabrat.medusa.data.library.FirebaseIntegrationTest#verifiesProgressWrittenByTheMacClient' com.priyabrat.medusa.test/androidx.test.runner.AndroidJUnitRunner)
printf '%s\n' "$RESULT"
if [[ "$RESULT" != *'OK (1 test)'* || "$RESULT" == *'Process crashed'* || "$RESULT" == *'FAILURES!!!'* ]]; then exit 1; fi
