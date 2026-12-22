package com.buildshare

import android.content.Context
import android.net.Uri
import androidx.work.Data
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.io.File

class Transfer(context: Context, params: WorkerParameters) : Worker(context, params) {
    private val session = Session(context)
    private val api = Api(session)
    private val resolver = context.contentResolver

    override fun onStopped() { api.cancel(permanent = true) }

    override fun doWork(): Result {
        val uri = Uri.parse(inputData.getString("uri"))
        val upload = inputData.getInt("project", 0)
        if (!session.signedIn || session.generation != inputData.getString("session")) return Result.failure()
        return try {
            val output = Data.Builder()
            if (upload > 0) {
                val analysis = api.upload(upload, id.toString()) { requireNotNull(resolver.openInputStream(uri)) }
                output.putString("job",analysis.getString("job_id"))
            } else {
                saveVerified(uri)
            }
            Result.success(output.build())
        } catch (e: Exception) {
            if (e is Api.Temporary && runAttemptCount < 2 && (e.waitMs ?: 0) <= 30000) Result.retry()
            else Result.failure(Data.Builder().putString("error", e.message?.take(300)).build())
        }
    }

    private fun saveVerified(uri: Uri) {
        val temp = File(applicationContext.cacheDir,"$id.apk")
        try {
            api.downloadVerified(inputData.getInt("artifact",0),temp,
                requireNotNull(inputData.getString("hash")),inputData.getLong("size",-1))
            check(session.generation == inputData.getString("session")) { "Account changed." }
            check(!isStopped)
            try {
                requireNotNull(resolver.openOutputStream(uri,"wt")).use { out ->
                    temp.inputStream().use { it.copyTo(out,65536) }
                }
            } catch (e: Exception) {
                runCatching { android.provider.DocumentsContract.deleteDocument(resolver,uri) }
                throw e
            }
        } finally { temp.delete() }
    }
}
