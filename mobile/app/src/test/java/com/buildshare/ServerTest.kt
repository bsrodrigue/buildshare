package com.buildshare

import org.junit.Assert.*
import org.junit.Test

class ServerTest {
    @Test fun validatesServerBeforeSendingCredentials() {
        assertEquals("https://example.org/server",serverAddress(" https://example.org/server/api/ ",false))
        assertEquals("http://10.0.2.2:8000",serverAddress("http://10.0.2.2:8000",true))
        for (invalid in listOf("http://example.org","https://user@example.org","https://server?query","file:///tmp","")) {
            assertThrows(Exception::class.java) { serverAddress(invalid,false) }
        }
    }
    @Test fun uploadRouting() {
        assertEquals("publish",uploadDecision(emptyList()))
        assertEquals("conflict",uploadDecision(listOf("app_conflict_signature")))
        assertEquals("duplicate",uploadDecision(listOf("app_conflict_signature","artifact_duplicate")))
        assertThrows(IllegalStateException::class.java) { uploadDecision(listOf("unknown")) }
    }
}
