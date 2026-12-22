package com.buildshare

import java.net.URI

fun serverAddress(input: String, debug: Boolean): String {
    val url = URI(input.trim().trimEnd('/').removeSuffix("/api"))
    require(url.host != null && url.userInfo == null && url.query == null && url.fragment == null &&
        (url.scheme == "https" || debug && url.scheme == "http")) { "Enter a valid HTTPS server URL" }
    return url.toASCIIString()
}

fun uploadDecision(decisions: List<String>): String = when {
    "artifact_duplicate" in decisions -> "duplicate"
    "app_conflict_signature" in decisions -> "conflict"
    decisions.isEmpty() -> "publish"
    else -> error("Unsupported upload decision. Update BuildShare.")
}
