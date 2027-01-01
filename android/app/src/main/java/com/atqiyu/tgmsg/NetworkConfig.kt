package com.atqiyu.tgmsg

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import java.io.File
import java.net.InetAddress
import java.util.TimeZone

/** DNS and timezone helpers for the Ubuntu guest. */
object NetworkConfig {
    private val FALLBACK_DNS = listOf("223.5.5.5", "1.1.1.1", "8.8.8.8")

    fun dnsServers(context: Context): List<String> {
        val result = LinkedHashSet<String>()
        try {
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            val network = cm?.activeNetwork
            if (network != null) {
                val caps = cm.getNetworkCapabilities(network)
                if (caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) {
                    val props = cm.getLinkProperties(network)
                    props?.dnsServers?.forEach { address: InetAddress ->
                        val host = address.hostAddress?.substringBefore('%')?.trim()
                        if (!host.isNullOrEmpty()) result.add(host)
                    }
                }
            }
        } catch (exc: Exception) {
            AppLogger.w("NetworkConfig", "读取系统 DNS 失败", exc)
        }
        if (result.isEmpty()) result.addAll(FALLBACK_DNS)
        return result.take(4)
    }

    /** Write /etc/resolv.conf content atomically so proot can bind-mount it. */
    @Synchronized
    fun writeResolvConf(context: Context, file: File): List<String> {
        val servers = dnsServers(context)
        val content = servers.joinToString("\n", postfix = "\n") { "nameserver $it" }
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, file.name + ".tmp")
        tmp.writeText(content, Charsets.UTF_8)
        if (!tmp.renameTo(file)) {
            file.writeText(content, Charsets.UTF_8)
            tmp.delete()
        }
        return servers
    }

    fun timezoneId(): String {
        val id = TimeZone.getDefault().id
        return if (id.isNullOrBlank()) "UTC" else id
    }
}
