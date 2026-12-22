package com.buildshare

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.*
import org.junit.Test
import java.io.ByteArrayOutputStream

class ApiTest {
    private val server = MockWebServer()
    private val session = object : Credentials {
        override val server = this@ApiTest.server.url("/").toString().trimEnd('/')
        override var access = "old"
        override val signedIn get() = access.isNotEmpty()
        override fun refresh() = "refresh"
        override fun save(url: String, token: String, refresh: String) { access = token }
        override fun clear() { access = "" }
    }
    private val api = Api(session)
    private fun reply(status: Int, data: String = "") =
        server.enqueue(MockResponse().setResponseCode(status).setBody(data))

    @After fun close() = server.shutdown()

    @Test fun refreshRetriesOnceAndExcludesBearer() {
        reply(401)
        reply(200,"""{"access":"fresh"}""")
        reply(200,"""[{"title":"QA"}]""")
        assertEquals("QA",api.list("projects/").single().text("title"))
        assertEquals("Bearer old",server.takeRequest().getHeader("Authorization"))
        val refresh = server.takeRequest()
        assertEquals("/api/auth/token/refresh/",refresh.path)
        assertNull(refresh.getHeader("Authorization"))
        assertEquals("""{"refresh":"refresh"}""",refresh.body.readUtf8())
        assertEquals("Bearer fresh",server.takeRequest().getHeader("Authorization"))
    }

    @Test fun invalidRefreshClearsSession() {
        reply(401)
        reply(401)
        assertThrows(Exception::class.java) { api.list("projects/") }
        assertFalse(session.signedIn)
        assertEquals(2,server.requestCount)
    }

    @Test fun loginAndStreamApk() {
        reply(200,"""{"access":"current","refresh":"secret"}""")
        reply(201,"""{"job_id":"job"}""")
        reply(204)
        reply(200,"""{"job_id":"job"}""")
        reply(200,"apk-bytes")
        api.login(session.server,"user@example.org","password",null)
        assertEquals("job",api.upload(4) { "apk-bytes".byteInputStream() }.text("job_id"))
        assertNull(server.takeRequest().getHeader("Authorization"))
        assertEquals("/api/binaries/upload-intent/",server.takeRequest().path)
        val body = server.takeRequest().body.readUtf8()
        assertTrue(body.contains("name=\"file\""))
        assertTrue(body.contains("apk-bytes"))
        assertEquals("/api/binaries/analyze-apk/job/",server.takeRequest().path)
        val saved = ByteArrayOutputStream()
        api.download(3) { saved }
        assertEquals("apk-bytes",saved.toString())
    }
}
