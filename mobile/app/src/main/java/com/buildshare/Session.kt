package com.buildshare

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class Session(context: Context) : Credentials {
    private val prefs = context.getSharedPreferences("session", Context.MODE_PRIVATE)
    private var expected = prefs.getString("generation", "").orEmpty()
    val generation get() = prefs.getString("generation", "").orEmpty()
    override var server = prefs.getString("server", "").orEmpty()
        private set
    override val signedIn get() = prefs.contains("refresh")
    override var access = ""

    private fun key(): SecretKey {
        val alias = "buildshare.session"
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        return store.getKey(alias, null) as? SecretKey ?: KeyGenerator.getInstance("AES", "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build())
            generateKey()
        }
    }

    override fun save(url: String, token: String, refresh: String) = synchronized(prefs) {
        check(expected == generation)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        cipher.updateAAD(url.toByteArray())
        val data = cipher.iv + cipher.doFinal(refresh.toByteArray())
        prefs.edit().putString("generation",java.util.UUID.randomUUID().toString()).putString("server", url).putString("refresh", Base64.encodeToString(data, Base64.NO_WRAP)).apply()
        expected = generation
        server = url
        access = token
    }

    override fun refresh(): String = synchronized(prefs) {
        check(expected == generation) { "Account changed. Sign in again." }
        try {
            decrypt()
        } catch (e: Exception) {
            clear()
            error("Saved session unavailable. Sign in again.")
        }
    }

    private fun decrypt(): String {
        val bytes = Base64.decode(prefs.getString("refresh", ""), Base64.DEFAULT)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
        cipher.updateAAD(server.toByteArray())
        return String(cipher.doFinal(bytes, 12, bytes.size - 12))
    }

    override fun clear() = synchronized(prefs) {
        access = ""
        if (expected == generation) prefs.edit().remove("generation").remove("refresh").apply()
        expected = ""
    }
}
