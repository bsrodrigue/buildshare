package com.buildshare

import org.json.JSONArray
import org.json.JSONObject
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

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

    private fun request(path: String, method: String, body: JSONObject? = null,
                        server: String? = null, apk: (() -> InputStream)? = null,
                        destination: (() -> OutputStream)? = null, retry: Boolean = true): String {
        val auth = server == null
        if (auth && session.access.isEmpty()) renew()
        val conn = URL("${server ?: session.server}/api/$path").openConnection() as HttpURLConnection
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
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = conn.responseCode
            if (code == 401) {
                if (!auth || !retry) throw Unauthorized()
                conn.disconnect()
                renew()
                return request(path, method, body, null, apk, destination, false)
            }
            if (code !in 200..299) {
                val raw = conn.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                val error = runCatching { JSONObject(raw) }.getOrNull()
                error(error?.optJSONObject("detail")?.optString("message")
                    ?: error?.optJSONArray("detail")?.optJSONObject(0)?.optString("msg")
                    ?: error?.optString("message", "Request failed ($code)") ?: "Request failed ($code)")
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

    fun list(path: String) = JSONArray(request(path, "GET")).rows()
    fun call(path: String, method: String = "GET", body: JSONObject? = null) = JSONObject(request(path, method, body))
    fun upload(project: Int, open: () -> InputStream): JSONObject {
        val job = call("binaries/upload-intent/", "POST", json("project_id" to project)).getString("job_id")
        request("binaries/upload/$job/", "POST", apk = open)
        return call("binaries/analyze-apk/$job/", "POST")
    }
    fun download(id: Int, open: () -> OutputStream) {
        request("binaries/artifacts/$id/download/", "GET", destination = open)
    }
}
