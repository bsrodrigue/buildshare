package com.buildshare

import org.json.JSONObject

fun MainActivity.review(result: JSONObject) {
    val flags = result.getJSONArray("decisions_needed")
    val decision = uploadDecision(List(flags.length()) { flags.getString(it) })
    push {
        page(getString(R.string.review_apk))
        card(result.text("package_name"),"Version ${result.text("version_name")}   ·   ${result.text("architecture")}")
        if (decision == "duplicate") {
            label(getString(R.string.this_build_is_already_available))
            action(getString(R.string.go_back)) { back() }
            return@push
        }
        val title = field(getString(R.string.application_title_optional))
        val details = field(getString(R.string.description_optional))
        title.id = R.id.review_title
        details.id = R.id.review_details
        fun publish(resolution: JSONObject? = null) {
            val data = json("job_id" to result.text("job_id"),"title" to title.text.toString().trim(),"description" to details.text.toString())
            if (resolution != null) data.put("resolution",resolution)
            mutate("binaries/process-apk/","POST",data) { rootPage(2); note(getString(R.string.build_queued)) }
        }
        if (decision == "publish") action(getString(R.string.process_build),true) { publish() }
        else {
            label(getString(R.string.signing_certificate_changed),20)
            label(getString(R.string.signature_conflict_hint))
            label("Incoming certificate: ${result.text("signature")}")
            action(getString(R.string.create_separate_application),true) {
                form(getString(R.string.identify_this_variant),getString(R.string.tag) to "") { publish(json("action" to "create_sibling","tag" to it.first())) }
            }
            result.getJSONArray("sibling_apps").rows().forEach { app ->
                action("Replace signature for ${app.text("title")} ${app.text("tag")}") {
                    confirm(getString(R.string.replace_signing_certificate_confirm), "Current certificate: ${app.text("app_signature")}\nExisting installations may require a reinstall.",getString(R.string.replace)) {
                        publish(json("action" to "override","application_id" to app.getInt("app_id")))
                    }
                }
            }
        }
    }
}

fun MainActivity.activityFeed(offset: Int = 0) {
    page(getString(R.string.activity))
    runTask({ api.list("binaries/jobs/", offset) }) { jobs ->
        if (jobs.isEmpty()) label(getString(R.string.your_uploads_will_appear_here),18)
        jobs.take(PAGE_SIZE).forEach { job ->
            val result = job.optJSONObject("output_data")
            val id = result?.optInt("application_id") ?: 0
            val title = job.text("app_title").ifEmpty { getString(R.string.apk_upload) }
            val status = job.text("status")
            card("$title   ·   $status",job.text("created_at").take(16).replace('T',' ')+"  "+job.text("error_message")) {
                when {
                    id > 0 -> push { releases(id) }
                    status == "ANALYZED" -> runTask({
                        api.call("binaries/analyze-apk/${job.text("id")}/", "POST")
                    }) { review(it) }
                    else -> refresh()
                }
            }
            if (status in listOf("PENDING","ANALYZED","QUEUED","STARTED","RETRYING")) {
                action(getString(R.string.cancel)) { mutate("binaries/jobs/${job.text("id")}/cancel/") }
            }
        }
        pagination(offset, jobs.size) { activityFeed(it) }
    }
}
