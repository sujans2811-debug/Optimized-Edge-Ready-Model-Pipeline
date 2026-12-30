// Playrupee for Android. Built by .github/workflows/android.yml.
//
// The APK holds three things:
//   - llama-server for arm64, built from llama.cpp in the workflow (jniLibs, so Android lets it run)
//   - Python (Chaquopy) to run the same playrupee/server.py as on the laptop
//   - the Playrupee files, copied from the repo at build time (assets)
// The model is not inside the APK. The app asks for it once and copies it in.
plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

val pyApp = file("build/generated/pyapp")
val copyPlayrupee by tasks.registering(Sync::class) {
    from(rootDir.parentFile) {
        include("playrupee/*.py", "playrupee/static/**", "app.py", "config.py", "data/eval.jsonl")
        exclude("playrupee/test_bank.py")
    }
    into(File(pyApp, "pyapp"))
}
tasks.named("preBuild") { dependsOn(copyPlayrupee) }

android {
    namespace = "com.playrupee.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.playrupee.app"
        minSdk = 28
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"
        ndk { abiFilters += listOf("arm64-v8a") }
    }
    signingConfigs {
        // A fixed key, so a new build installs over the old one.
        getByName("debug") {
            storeFile = file("../debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }
    sourceSets {
        getByName("main") { assets.srcDir(pyApp) }
    }
    packaging {
        // Keeps libllama_server.so as a real file on the phone, so it can be started.
        jniLibs { useLegacyPackaging = true }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip { install("requests") }
    }
}
