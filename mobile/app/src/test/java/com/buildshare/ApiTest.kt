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

    private fun unavailable() {
        server.enqueue(MockResponse().setResponseCode(503).setHeader("Retry-After", "0"))
    }

    @Test fun retriesPagedReads() {
        unavailable()
        reply(200, "[]")
        assertTrue(api.list("binaries/releases/?application_id=1",50).isEmpty())
        assertEquals("/api/binaries/releases/?application_id=1&limit=51&offset=50",server.takeRequest().path)
        assertEquals(2, server.requestCount)
    }

    @Test fun unsafeCreationIsNotReplayed() {
        unavailable()
        assertThrows(Api.Temporary::class.java) { api.call("projects/", "POST", json("title" to "Demo")) }
        assertEquals(1,server.requestCount)
    }

    @Test fun resumesAnalyzedIntentWithSameKey() {
        unavailable()
        reply(201,"""{"job_id":"job","status":"ANALYZED"}""")
        reply(200,"""{"job_id":"job"}""")
        api.upload(4,"operation") { error("APK must not be uploaded again") }
        val first = server.takeRequest().body.readUtf8()
        assertTrue(first.contains("operation"))
        assertEquals(first,server.takeRequest().body.readUtf8())
        assertEquals("/api/binaries/analyze-apk/job/",server.takeRequest().path)
    }

    @Test fun verifiesDigestAndSizeBeforeExport() {
        val temp = java.io.File.createTempFile("build",".apk")
        try {
            val digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            reply(200,"abc")
            api.downloadVerified(1,temp,digest,3)
            assertEquals("abc",temp.readText())
            reply(200,"abd")
            assertThrows(IllegalStateException::class.java) { api.downloadVerified(1,temp,digest,3) }
            reply(200,"abc")
            assertThrows(IllegalStateException::class.java) { api.downloadVerified(1,temp,digest,4) }
        } finally { temp.delete() }
    }

    @Test fun transientRetriesAreBounded() {
        repeat(4) { unavailable() }
        assertThrows(Api.Temporary::class.java) { api.list("projects/") }
        assertEquals(4, server.requestCount)
    }
}
