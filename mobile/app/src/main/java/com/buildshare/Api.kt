package com.buildshare

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.DigestOutputStream
import java.security.MessageDigest
import java.io.IOException
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

const val PAGE_SIZE = 50

fun json(vararg pairs: Pair<String, Any>) = JSONObject(mapOf(*pairs))
fun JSONArray.rows() = List(length()) { getJSONObject(it) }
fun JSONObject.text(key: String) = if (isNull(key)) "" else optString(key)

interface Credentials {
    val server: String
    val signedIn: Boolean
    var access: String
    fun save(url: String, token: String, refresh: String)
    fun refresh(): String
    fun clear()
}

class Api(val session: Credentials) {
    private class Unauthorized : Exception("Check your credentials or sign in again.")

    class Temporary(message: String, val waitMs: Long? = null) : IOException(message)
    @Volatile private var cancelled = false
    @Volatile private var connection: HttpURLConnection? = null
    fun cancel(permanent: Boolean = false) {
        if (permanent) cancelled = true
        connection?.disconnect()
    }

    private fun request(path: String, method: String, body: JSONObject? = null,
                        server: String? = null, apk: (() -> InputStream)? = null,
                        destination: (() -> OutputStream)? = null): String {
        val safe = method == "GET" || apk != null || body?.has("idempotency_key") == true ||
            path.startsWith("binaries/analyze-apk/") || path == "binaries/process-apk/" ||
            path == "auth/token/refresh/"
        var attempt = 0
        while (true) {
            if (cancelled || Thread.currentThread().isInterrupted) throw InterruptedException()
            try {
                return exchange(path, method, body, server, apk, destination)
            } catch (e: IOException) {
                if (e !is Temporary && e !is SocketException && e !is SocketTimeoutException &&
                    e !is UnknownHostException && e !is java.io.EOFException) throw e
                if (cancelled || !safe) throw e
                val delay = (e as? Temporary)?.waitMs ?: kotlin.random.Random.nextLong(250L shl attempt, 500L shl attempt)
                if (++attempt > 3 || delay > 30_000) throw Temporary(e.message ?: "Connection interrupted", delay)
                Thread.sleep(delay)
            }
        }
    }

    private fun exchange(path: String, method: String, body: JSONObject? = null,
                        server: String? = null, apk: (() -> InputStream)? = null,
                        destination: (() -> OutputStream)? = null, retry: Boolean = true): String {
        val auth = server == null
        if (auth && session.access.isEmpty()) renew()
        val conn = URL("${server ?: session.server}/api/$path").openConnection() as HttpURLConnection
        connection = conn
        try {
            conn.instanceFollowRedirects = false
            conn.requestMethod = method
            conn.connectTimeout = 15000
            conn.readTimeout = 120000
            if (auth) conn.setRequestProperty("Authorization", "Bearer ${session.access}")
            if (apk != null) {
                val boundary = UUID.randomUUID().toString()
                conn.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
                conn.doOutput = true
                conn.setChunkedStreamingMode(65536)
                conn.outputStream.use { out ->
                    out.write("--$boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"build.apk\"\r\nContent-Type: application/vnd.android.package-archive\r\n\r\n".toByteArray())
                    apk().use { it.copyTo(out, 65536) }
                    out.write("\r\n--$boundary--\r\n".toByteArray())
                }
            } else if (body != null) {
                conn.setRequestProperty("Content-Type", "application/json")
                conn.doOutput = true
                val bytes = body.toString().toByteArray()
                conn.setFixedLengthStreamingMode(bytes.size)
                conn.outputStream.use { it.write(bytes) }
            }
            val code = conn.responseCode
            if (code == 401) {
                if (!auth || !retry) throw Unauthorized()
                conn.disconnect()
                renew()
                return exchange(path, method, body, null, apk, destination, false)
            }
            if (code !in 200..299) {
                val raw = conn.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                val error = runCatching { JSONObject(raw) }.getOrNull()
                val detail = error?.optJSONObject("detail")
                val message = detail?.optString("message")
                    ?: error?.optJSONArray("detail")?.optJSONObject(0)?.optString("msg")
                    ?: error?.optString("message", "Request failed ($code)") ?: "Request failed ($code)"
                if (code in setOf(408,429,502,503,504)) {
                    val seconds = conn.getHeaderField("Retry-After")?.toLongOrNull()
                    throw Temporary(message, seconds?.coerceIn(0,86400)?.times(1000))
                }
                val ref = conn.getHeaderField("X-Request-ID")
                error(if (code >= 500 && ref != null) "$message ($ref)" else message)
            }
            if (code == 204) return "{}"
            return conn.inputStream.use { stream ->
                if (destination == null) stream.bufferedReader().readText()
                else {
                    destination().use { stream.copyTo(it, 65536) }
                    "{}"
                }
            }
        } finally {
            conn.disconnect()
            connection = null
        }
    }

    private fun renew() {
        try {
            val data = request("auth/token/refresh/", "POST", json("refresh" to session.refresh()), session.server)
            session.access = JSONObject(data).getString("access")
        } catch (e: Unauthorized) {
            session.clear()
            throw e
        }
    }

    fun login(address: String, email: String, password: String, names: Pair<String,String>?) {
        val server = serverAddress(address, BuildConfig.DEBUG)
        val credentials = json("email" to email.trim(), "password" to password)
        if (names != null) request("auth/register/", "POST", JSONObject(credentials.toString())
            .put("first_name", names.first).put("last_name", names.second), server)
        val tokens = JSONObject(request("auth/login/", "POST", credentials, server))
        session.save(server, tokens.getString("access"), tokens.getString("refresh"))
    }

    fun list(path: String, offset: Int = 0): List<JSONObject> {
        val separator = if ('?' in path) '&' else '?'
        return JSONArray(request("$path${separator}limit=${PAGE_SIZE + 1}&offset=$offset", "GET")).rows()
    }

    fun allTags(path: String): List<JSONObject> = buildList {
        do {
            val batch = list(path, size)
            addAll(batch)
        } while (batch.size > PAGE_SIZE)
    }

    fun call(path: String, method: String = "GET", body: JSONObject? = null) = JSONObject(request(path, method, body))
    fun upload(project: Int, operation: String = UUID.randomUUID().toString(), open: () -> InputStream): JSONObject {
        val intent = call("binaries/upload-intent/", "POST", json("project_id" to project, "idempotency_key" to operation))
        val job = intent.getString("job_id")
        if (intent.text("status") == "ANALYZED") return call("binaries/analyze-apk/$job/", "POST")
        request("binaries/upload/$job/", "POST", apk = open)
        return call("binaries/analyze-apk/$job/", "POST")
    }
    fun downloadVerified(id: Int, temp: File, expected: String, size: Long) {
        val digest = MessageDigest.getInstance("SHA-256")
        download(id) {
            digest.reset()
            DigestOutputStream(temp.outputStream(), digest)
        }
        val hash = digest.digest().joinToString("") { "%02x".format(it) }
        check(hash == expected && (size < 0 || size == temp.length())) {
            "Incomplete or changed APK. Download again."
        }
    }

    fun download(id: Int, open: () -> OutputStream) {
        request("binaries/artifacts/$id/download/", "GET", destination = open)
    }
}
