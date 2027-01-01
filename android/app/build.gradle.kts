plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.atqiyu.tgmsg"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.atqiyu.tgmsg"
        minSdk = 26
        targetSdk = 36
        versionCode = 901
        versionName = "0.9.1"
    }

    val keystorePath = System.getenv("TGMSG_ANDROID_KEYSTORE")
    signingConfigs {
        if (!keystorePath.isNullOrBlank()) {
            create("release") {
                storeFile = file(keystorePath)
                storePassword = System.getenv("TGMSG_ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("TGMSG_ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("TGMSG_ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
        }
        release {
            // CI supplies a persistent keystore via env vars; without one the
            // build remains installable by falling back to the debug key.
            signingConfig = signingConfigs.findByName("release")
                ?: signingConfigs.getByName("debug")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlin {
        compilerOptions {
            jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
        }
    }

    buildFeatures {
        buildConfig = true
    }

    packaging {
        jniLibs {
            // The proot executable/loader and launcher must live in nativeLibraryDir
            // as real, executable files on disk.
            useLegacyPackaging = true
        }
        resources {
            excludes += setOf("META-INF/*.kotlin_module")
        }
    }

    androidResources {
        // Already-compressed prebuilt tarballs and ELF libraries.
        noCompress += listOf("tgz")
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    // Real org.json implementation for JVM unit tests (android.jar only has stubs).
    testImplementation("org.json:json:20240303")
}

val checkAndroidAssets = tasks.register("checkAndroidAssets") {
    group = "verification"
    description = "Verify generated rootfs/payload assets exist before building"
    doLast {
        val missing = listOf("manifest.json", "rootfs.tgz", "payload.tgz").filter {
            !file("src/main/assets/$it").isFile
        }
        if (missing.isNotEmpty()) {
            throw GradleException(
                "缺少 Android 运行时资源: ${missing.joinToString()}。" +
                    "请先在仓库根目录运行: python android/scripts/build_rootfs.py && " +
                    "python android/scripts/build_payload.py && python android/scripts/prepare_assets.py",
            )
        }
    }
}

tasks.configureEach {
    if (name == "preBuild") {
        dependsOn(checkAndroidAssets)
    }
}
