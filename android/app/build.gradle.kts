import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python") // runs the PC app's own Python code on the phone
}

val pc = rootDir.resolve("../app") // the PC app: its code and its screens
val appVersion = pc.resolve("version.txt").readText().trim()
val keys = rootDir.resolve("keystore.properties").takeIf { it.exists() }?.let { f -> Properties().apply { f.inputStream().use(::load) } }

android {
    namespace = "com.lodatracker.phone"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.lodatracker.phone"
        minSdk = 26
        targetSdk = 35
        versionName = appVersion
        versionCode = appVersion.split(".").map { it.toInt() }.let { (a, b, c) -> a * 10000 + b * 100 + c }
        // phones are arm64; the emulator on a PC is x86_64
        ndk { abiFilters += if (project.hasProperty("release")) listOf("arm64-v8a") else listOf("arm64-v8a", "x86_64") }
    }
    packaging { jniLibs.useLegacyPackaging = true } // keeps the Python engine compressed: a smaller APK
    buildFeatures { buildConfig = true }
    sourceSets["main"].assets.srcDirs(pc.resolve("ui"), "src/main/phone", layout.buildDirectory.dir("shared"))
    signingConfigs {
        if (keys != null) create("release") {
            storeFile = rootDir.resolve(keys.getProperty("file")); storePassword = keys.getProperty("password")
            keyAlias = keys.getProperty("alias"); keyPassword = keys.getProperty("password")
        }
    }
    buildTypes { getByName("release") { signingConfig = signingConfigs.findByName("release") } }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}

/* Files the Python code opens beside itself: on Android they come from the app's assets (see mobile.py). */
val shared by tasks.registering(Sync::class) {
    from(pc) { include("loda_page.js", "version.txt") }
    from(rootDir.resolve("../web/dist")) { into("web") }
    into(layout.buildDirectory.dir("shared/shared"))
    val code = providers.exec { commandLine("git", "rev-parse", "--short=7", "HEAD"); isIgnoreExitValue = true }.standardOutput.asText
    doLast { destinationDir.resolve("version.txt").writeText("$appVersion\n${code.get().trim()}, Android\n") } // as version.py does on the PC
    outputs.upToDateWhen { false }
}
tasks.named("preBuild") { dependsOn(shared) }

chaquopy {
    defaultConfig {
        version = "3.12"
        if (System.getProperty("os.name").startsWith("Windows")) buildPython("py", "-3.12") else buildPython("python3.12")
        pip { install("pg8000==1.31.6"); install("certifi==2026.11.20"); install("requests==2.32.5") }
    }
    sourceSets.getByName("main") { srcDir(pc) }
}

dependencies { implementation("androidx.webkit:webkit:1.12.1") }
