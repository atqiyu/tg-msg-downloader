package com.atqiyu.tgmsg

import android.app.Application

class TgmsgApp : Application() {
    override fun onCreate() {
        super.onCreate()
        AppLogger.init(this)
        ContainerRuntime.init(this)
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            AppLogger.e("Crash", "Uncaught exception in ${thread.name}", throwable)
            previous?.uncaughtException(thread, throwable)
        }
    }
}
