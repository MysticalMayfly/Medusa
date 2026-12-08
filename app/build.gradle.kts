import java.util.Properties

plugins {
    id("com.google.gms.google-services")
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.androidx.baselineprofile)
}

// Release key (kept out of git). Same key signs debug + release so the TV can always update.
val keystoreProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
val hasReleaseKey = keystoreProps.getProperty("storeFile") != null

// The central catalogue's Supabase project (git-ignored). The key is the publishable one: it can only read the view.
val supabaseProps = Properties().apply {
    val f = rootProject.file("supabase.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

/** The release version, written as v1.3.40 everywhere (Prince, 2026-12-08). Raise it by one for every release. */
val MEDUSA_VERSION = "1.3.41"

android {
    namespace = "com.priyabrat.medusa"
    compileSdk {
        version = release(37)
    }

    defaultConfig {
        applicationId = "com.priyabrat.medusa"
        minSdk = 34
        targetSdk = 37
        // The version is the only number set by hand (docs/RULES.md rule 4): v1.3.40, then v1.3.41, ...
        // Android's hidden versionCode is worked out from it, so it always goes up: 1.3.40 -> 1003040.
        versionName = MEDUSA_VERSION
        versionCode = MEDUSA_VERSION.split(".").map { it.toInt() }.let { (major, minor, patch) -> major * 1_000_000 + minor * 1_000 + patch }

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "SUPABASE_URL", "\"${supabaseProps.getProperty("url", "")}\"")
        buildConfigField("String", "SUPABASE_KEY", "\"${supabaseProps.getProperty("publishableKey", "")}\"")
        // Google sign-in: the web client id is the audience of the ID token Supabase checks (public, not a secret).
        buildConfigField("String", "GOOGLE_WEB_CLIENT_ID", "\"${supabaseProps.getProperty("googleWebClientId", "")}\"")
    }

    signingConfigs {
        if (hasReleaseKey) {
            create("medusa") {
                storeFile = rootProject.file(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        debug {
            if (hasReleaseKey) signingConfig = signingConfigs.getByName("medusa")
        }
        release {
            optimization {
                enable = true
                packageScope = setOf("androidx.**", "kotlin.**", "kotlinx.**")
            }
            proguardFiles("proguard-rules.pro")
            if (hasReleaseKey) signingConfig = signingConfigs.getByName("medusa")
        }
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
}

// Speed: screen state in ui/model is immutable, so Compose can skip cards and rows that did not change.
composeCompiler {
    stabilityConfigurationFiles.add(project.layout.projectDirectory.file("compose-stability.conf"))
}

dependencies {
    implementation(platform("com.google.firebase:firebase-bom:34.7.0"))
    implementation("com.google.firebase:firebase-auth")
    implementation("com.google.firebase:firebase-firestore")
    implementation("com.google.zxing:core:3.5.3")
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.core.ktx)
    implementation(libs.material)
    // Compose for TV (UI). Screens live in ui/, data comes only through data/MedusaRepository.
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.foundation)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.tv.material)
    // Posters and backdrops from TMDB's image server (one image library, as the stage 1 plan said).
    implementation(libs.coil.compose)
    implementation(libs.coil.network)
    implementation(libs.androidx.webkit)   // document-start script in the trailer player (no AV1)
    // Carousel trailers: YouTube's own embedded player in a WebView (no stream extraction; the stage 1 plan).
    implementation(libs.youtube.player)
    // Sign in with Google (Credential Manager), exchanged for a Supabase session.
    implementation(libs.credentials)
    implementation(libs.credentials.play)
    implementation(libs.googleid)
    // Speed: installs the baseline profile (src/release/generated/baselineProfiles) so the TV runs
    // Medusa's scrolling and focus code precompiled from the first launch instead of interpreted.
    implementation(libs.androidx.profileinstaller)
    baselineProfile(project(":baselineprofile"))
    debugImplementation(libs.androidx.compose.ui.tooling)
    testImplementation(libs.junit)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
}
