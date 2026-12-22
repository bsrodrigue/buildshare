package com.buildshare

import com.google.android.material.dialog.MaterialAlertDialogBuilder
import org.json.JSONObject

fun MainActivity.projects(offset: Int = 0) {
    page(getString(R.string.projects))
    action(getString(R.string.new_project),true) { edit("projects/",getString(R.string.new_project)) }
    runTask({ api.list("projects/", offset) }) { rows ->
        if (rows.isEmpty()) {
            label(getString(R.string.your_workspace_is_ready),22)
            label(getString(R.string.empty_projects_hint))
        } else label(getString(R.string.projects) + "  ·  " + minOf(rows.size,PAGE_SIZE),18)
        rows.take(PAGE_SIZE).forEach { row ->
            card(row.text("title"),listOf(row.text("role"),row.text("description")).filter { it.isNotBlank() }.joinToString("   ·   ")) {
                push { project(row.getInt("id")) }
            }
        }
        pagination(offset, rows.size) { projects(it) }
    }
}

fun MainActivity.edit(path: String, title: String, row: JSONObject? = null) {
    form(title,getString(R.string.title) to row?.text("title").orEmpty(),getString(R.string.description) to row?.text("description").orEmpty()) {
        mutate(path,if (row == null) "POST" else "PUT",json("title" to it[0],"description" to it[1]))
    }
}

fun MainActivity.manage(path: String, kind: String, row: JSONObject) {
    val editTitle = if (kind == "project") getString(R.string.edit_project) else getString(R.string.edit_application)
    action(editTitle) { edit(path,editTitle,row) }
    action(if (kind == "project") getString(R.string.delete_project) else getString(R.string.delete_application)) {
        confirm("${getString(R.string.delete)} ${row.text("title")}?", getString(R.string.delete_warning),getString(R.string.delete)) {
            mutate(path,"DELETE",done=::back)
        }
    }
}

fun MainActivity.project(id: Int, offset: Int = 0) {
    page(getString(R.string.project))
    val path = "projects/$id/"
    runTask({ api.call(path) to api.list("binaries/applications/?project_id=$id", offset) }) { (row,apps) ->
        page(row.text("title"))
        val admin = row.text("role") == "ADMIN"
        label(row.text("description"))
        if (admin) action(getString(R.string.upload_apk),true) { upload(id) }
        action(getString(R.string.team_members)) { push { members(id,admin) } }
        label(getString(R.string.applications),21)
        if (apps.isEmpty()) label(getString(R.string.no_builds_yet))
        apps.take(PAGE_SIZE).forEach { app ->
            val latest = app.optJSONObject("latest_release")?.text("version_id") ?: getString(R.string.no_releases)
            card(app.text("title"),"${app.text("app_id")}\n$latest   ${app.text("tag")}") { push { releases(app.getInt("id")) } }
        }
        if (admin) {
            action(getString(R.string.release_tags)) { push { tags(id) } }
            manage(path,"project",row)
        }
        pagination(offset, apps.size) { project(id,it) }
    }
}

fun MainActivity.members(project: Int, admin: Boolean, offset: Int = 0) {
    page(getString(R.string.team_members))
    val path = "projects/$project/"
    if (admin) action(getString(R.string.invite_teammate),true) {
        form(getString(R.string.send_invitation),getString(R.string.email) to "") { values ->
            val roles = arrayOf("MEMBER","ADMIN")
            MaterialAlertDialogBuilder(this).setTitle(getString(R.string.invite_as)).setItems(roles) { _,i ->
                mutate(path+"invitations/","POST",json("email" to values.first(),"role" to roles[i])) { note(getString(R.string.invitation_sent)) }
            }.show()
        }
    }
    runTask({ api.list(path+"members/", offset) to api.call("auth/me/").getInt("id") }) { (people,me) ->
        people.take(PAGE_SIZE).forEach { person ->
            val id = person.getInt("user_id")
            val email = person.text("email")
            card(email,person.text("role"))
            if (admin && id != me || !admin && id == me) {
                val title = if (id == me) getString(R.string.leave_project) else getString(R.string.remove_member)
                action(title) { confirm("$title?",email,title) {
                    mutate(path+"members/$id/","DELETE") { if (id == me) rootPage(1) else refresh() }
                } }
            }
        }
        pagination(offset, people.size) { members(project,admin,it) }
    }
}

fun MainActivity.inbox(offset: Int = 0) {
    page(getString(R.string.inbox))
    runTask({ api.list("projects/invitations/me/", offset) to api.list("notifications/", offset) }) { (invites,items) ->
        if (invites.isEmpty() && items.isEmpty()) label(getString(R.string.you_re_all_caught_up),20)
        invites.take(PAGE_SIZE).forEach { item ->
            card(item.text("project_title"),"Invited by ${item.text("inviter")} as ${item.text("role")}")
            val path = "projects/invitations/${item.text("id")}/"
            action(getString(R.string.accept_invitation),true) { mutate(path+"accept/") }
            action(getString(R.string.decline)) { mutate(path+"reject/") }
        }
        val unread = items.take(PAGE_SIZE).filter { it.isNull("read_at") }
        if (unread.isNotEmpty()) action(getString(R.string.mark_all_as_read)) {
            mutate("notifications/bulk_mark_as_read/","POST",json("notification_ids" to unread.map { it.text("id") }))
        }
        items.take(PAGE_SIZE).forEach { item ->
            val prefix = if (item.isNull("read_at")) "●  " else ""
            card(prefix+item.text("title"),item.text("body")) {
                mutate("notifications/${item.text("id")}/mark_as_read/") {
                    val id = item.optJSONObject("payload")?.optInt("application_id") ?: 0
                    if (id > 0) push { releases(id) } else refresh()
                }
            }
        }
        pagination(offset, maxOf(invites.size, items.size)) { inbox(it) }
    }
}
