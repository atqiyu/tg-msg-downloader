package com.atqiyu.tgmsg

import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.file.Files
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class AppPathsTest {
    @Test
    fun ensureBaseDirsIsSafeUnderConcurrentCalls() {
        val root = Files.createTempDirectory("tgmsg-paths-test").toFile().resolve("fresh")
        try {
            val dirs = AppPaths(root)
            val threads = 8
            val pool = Executors.newFixedThreadPool(threads)
            val start = CountDownLatch(1)
            val failures = java.util.concurrent.CopyOnWriteArrayList<Throwable>()
            repeat(threads) {
                pool.execute {
                    try {
                        start.await()
                        dirs.ensureBaseDirs()
                    } catch (exc: Throwable) {
                        failures.add(exc)
                    }
                }
            }
            start.countDown()
            pool.shutdown()
            assertTrue(pool.awaitTermination(10, TimeUnit.SECONDS))
            assertTrue("failures: $failures", failures.isEmpty())
            assertTrue(dirs.data.isDirectory)
            assertTrue(dirs.prootTmp.isDirectory)
        } finally {
            root.parentFile?.deleteRecursively()
        }
    }
}
