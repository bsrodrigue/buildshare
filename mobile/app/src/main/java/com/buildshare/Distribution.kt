package com.buildshare

import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject

fun MainActivity.releases(id: Int, offset: Int = 0) {
    page(getString(R.string.releases))
    val path = "binaries/applications/$id/"
    runTask({ api.call(path) to api.list("binaries/releases/?application_id=$id", offset) }) { (app,rows) ->
        page(app.text("title"))
        val pid = app.getInt("project")
        val admin = app.text("project_role") == "ADMIN"
        label(app.text("app_id"))
        label(app.text("description"))
        if (admin) action(getString(R.string.upload_build),true) { upload(pid) }
        label(getString(R.string.release_history),21)
        if (rows.isEmpty()) label(getString(R.string.no_releases))
        rows.take(PAGE_SIZE).forEach { row ->
            val tags = row.getJSONArray("tags").rows().joinToString("  ·  ") { it.text("name") }
            card("${row.text("version_id")}  (${row.text("version_code")})",
                "${row.getJSONArray("artifacts").length()} builds   ·   ${row.text("open_bugs_count")} open issues\n$tags".trim()) {
                push { release(row.getInt("id"),pid,admin) }
            }
        }
        if (admin) manage(path,"application",app)
        pagination(offset, rows.size) { releases(id,it) }
    }
}

fun MainActivity.release(id: Int, project: Int, admin: Boolean, offset: Int = 0) {
    page(getString(R.string.release))
    val path = "binaries/releases/$id/"
    runTask({ api.call(path) to api.list(path+"bugs/", offset) }) { (row,bugs) ->
        page("Version ${row.text("version_id")}")
        label(row.text("release_notes"))
        val current = row.getJSONArray("tags").rows()
        label(current.joinToString("  ·  ") { it.text("name") })
        if (admin) action(getString(R.string.assign_tags)) {
            runTask({ api.allTags("binaries/projects/$project/tags/") }) { tags ->
                val selected = BooleanArray(tags.size) { index -> current.any { it.getInt("id") == tags[index].getInt("id") } }
                if (tags.isEmpty()) push { tags(project) }
                else MaterialAlertDialogBuilder(this).setTitle(getString(R.string.release_tags))
                    .setMultiChoiceItems(tags.map { it.text("name") }.toTypedArray(),selected) { _,i,b -> selected[i] = b }
                    .setPositiveButton(getString(R.string.save)) { _,_ ->
                        val ids = tags.filterIndexed { i,_ -> selected[i] }.map { it.getInt("id") }
                        mutate(path,"PATCH",json("tag_ids" to ids))
                    }.setNegativeButton(getString(R.string.cancel),null).show()
            }
        }
        label(getString(R.string.builds),21)
        row.getJSONArray("artifacts").rows().forEach { file ->
            val size = android.text.format.Formatter.formatShortFileSize(this,file.optLong("size"))
            val arch = file.text("architecture").ifEmpty { getString(R.string.universal) }
            card("$arch   ·   $size","${file.text("created_at").take(10)}   ·   ${file.text("hash").take(12)}")
            action(getString(R.string.download_apk),true) { download(file.getInt("id"),file.getString("hash"),file.optLong("size",-1)) }
        }
        label(getString(R.string.feedback),21)
        action(getString(R.string.report_an_issue)) {
            form(getString(R.string.report_an_issue),getString(R.string.description) to "") {
                runTask({ api.call(path+"bugs/","POST",json("description" to it.first())) }) { bug ->
                    push { issue(bug.text("id"),admin) }
                }
            }
        }
        bugs.take(PAGE_SIZE).forEach { bug ->
            card(bug.text("description"),"${bug.text("status")}   ·   ${bug.text("messages_count")} messages") {
                push { issue(bug.text("id"),admin) }
            }
        }
        pagination(offset, bugs.size) { release(id,project,admin,it) }
    }
}

fun MainActivity.tags(id: Int, offset: Int = 0) {
    page(getString(R.string.release_tags))
    val path = "binaries/projects/$id/tags/"
    action(getString(R.string.create_tag),true) {
        form(getString(R.string.create_tag),getString(R.string.name) to "", getString(R.string.color) to "#324DC5") { mutate(path,"POST",json("name" to it[0],"color" to it[1])) }
    }
    runTask({ api.list(path, offset) }) { tags ->
        tags.take(PAGE_SIZE).forEach { tag ->
            card(tag.text("name"),tag.text("color"))
            action(getString(R.string.delete_tag)) {
                confirm(getString(R.string.delete_tag_confirm),tag.text("name"),getString(R.string.delete)) { mutate("binaries/tags/${tag.getInt("id")}/","DELETE") }
            }
        }
        pagination(offset, tags.size) { tags(id,it) }
    }
}

fun MainActivity.issue(id: String, admin: Boolean, offset: Int = 0) {
    page(getString(R.string.issue))
    val path = "binaries/bugs/$id/"
    runTask({ api.call(path) to api.list(path+"messages/", offset) }) { (bug,messages) ->
        card(bug.text("description"),bug.text("status"))
        val step = when (bug.text("status")) {
            "DRAFT" -> "publish"
            "RESOLVED" -> "reopen"
            else -> if (admin) "resolve" else null
        }
        if (step != null) action(when(step) { "publish" -> getString(R.string.publish); "reopen" -> getString(R.string.reopen); else -> getString(R.string.resolve) },true) { mutate(path+"transitions/$step/") }
        action(getString(R.string.edit_description)) {
            form(getString(R.string.edit_issue),getString(R.string.description) to bug.text("description")) { mutate(path,"PATCH",json("description" to it.first())) }
        }
        label(getString(R.string.discussion),21)
        messages.take(PAGE_SIZE).forEach { card(it.optJSONObject("user")?.text("email") ?: getString(R.string.team),it.text("text")) }
        action(getString(R.string.add_message)) { form(getString(R.string.add_message),getString(R.string.message) to "") { mutate(path+"messages/","POST",json("text" to it.first())) } }
        pagination(offset, messages.size) { issue(id,admin,it) }
    }
}
