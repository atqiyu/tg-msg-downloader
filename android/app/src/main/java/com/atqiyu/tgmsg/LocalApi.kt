package com.atqiyu.tgmsg

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

data class ApiResponse(
    val code: Int,
    val body: String,
)

/** Minimal HTTP client for the token-protected loopback service. */
object LocalApi {
    fun request(
        port: Int,
        token: String,
        method: String,
        path: String,
        timeoutMs: Int = 3_000,
        body: String? = null,
    ): ApiResponse {
        val url = URL("http://127.0.0.1:$port$path")
        val connection = url.openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = timeoutMs
            connection.readTimeout = timeoutMs
            connection.instanceFollowRedirects = false
            connection.setRequestProperty("X-Tgmsg-Token", token)
            connection.setRequestProperty("Accept", "application/json")
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                val bytes = body.toByteArray(Charsets.UTF_8)
                connection.setFixedLengthStreamingMode(bytes.size)
                connection.outputStream.use { it.write(bytes) }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            return ApiResponse(code, body)
        } catch (exc: IOException) {
            throw exc
        } finally {
            connection.disconnect()
        }
    }
}
