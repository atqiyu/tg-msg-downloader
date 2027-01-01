package com.atqiyu.tgmsg

import java.io.File

/** All persistent paths owned by the app (private internal storage). */
class AppPaths(rootDir: File) {
    val root: File = rootDir
    val rootfs: File = File(root, "rootfs")
    val app: File = File(root, "app")
    val data: File = File(root, "data")
    val meta: File = File(root, "meta")
    val tmp: File = File(root, "tmp")
    val run: File = File(root, "run")
    val logs: File = File(root, "logs")
    val prootTmp: File = File(tmp, "proot")
    val resolvConf: File = File(run, "resolv.conf")
    val containerPid: File = File(run, "container.pid")
    val appLog: File = File(logs, "app.log")
    val containerLog: File = File(logs, "container.log")
    val rootfsMarker: File = File(meta, "rootfs.sha256")
    val payloadMarker: File = File(meta, "payload.sha256")

    @Synchronized
    fun ensureBaseDirs() {
        for (dir in listOf(root, data, meta, tmp, run, logs, prootTmp)) {
            // mkdirs() may return false when another thread created the directory
            // concurrently, so verify the directory really exists before failing.
            if (!dir.exists() && !dir.mkdirs() && !dir.exists()) {
                throw java.io.IOException("无法创建目录: ${dir.absolutePath}")
            }
        }
    }
}
