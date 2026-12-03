package com.jiawoheng.jiawoheng_client.capture

import android.content.Context
import android.content.Intent
import android.app.AlarmManager
import android.app.PendingIntent
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.security.MessageDigest
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** App-private, account-scoped AES-GCM files. Plain audio is never written to disk. */
class ClipVault(context: Context, owner: String) {
    private val app=context.applicationContext
    companion object {
        private val lock = Any()
        private const val TTL=24L*60*60*1000
        /** Expiry is checked on every read; an inexact OS alarm also removes idle files. */
        fun cleanup(context:Context) = synchronized(lock) {
            val root=File(context.noBackupFilesDir,"life-capture")
            val cutoff=System.currentTimeMillis()-TTL
            var next=Long.MAX_VALUE
            root.listFiles()?.filter { it.isDirectory && it.name.matches(Regex("[a-f0-9]{64}")) }?.forEach { folder ->
                folder.listFiles()?.filter { it.isFile }?.forEach { file ->
                    if(file.lastModified()<=cutoff) file.delete()
                    else next=minOf(next,file.lastModified()+TTL)
                }
            }
            val alarm=context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            val pending=PendingIntent.getBroadcast(context,7205,Intent(context,ClipCleanupReceiver::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            if(next==Long.MAX_VALUE) alarm.cancel(pending)
            else alarm.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,maxOf(next,System.currentTimeMillis()+60_000),pending)
        }
    }
    private val folder = File(context.noBackupFilesDir, "life-capture/" + MessageDigest.getInstance("SHA-256")
        .digest(owner.toByteArray()).joinToString("") { "%02x".format(it) }).apply { mkdirs() }
    private fun key(): SecretKey = synchronized(lock) {
        val alias = "jiawoheng.life-capture"
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return@synchronized it }
        KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }
    private fun path(id: String, extension: String): File {
        require(UUID.fromString(id).toString() == id)
        return File(folder, "$id.$extension")
    }
    private fun write(file: File, bytes: ByteArray) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val temp = File(file.path + ".tmp")
        try {
            temp.outputStream().use { it.write(cipher.iv); it.write(cipher.doFinal(bytes)) }
            if (!temp.renameTo(file)) throw IllegalStateException("无法保存本地加密片段")
        } finally { temp.delete() }
    }
    private fun read(file: File): ByteArray {
        require(file.length() in 28..3_100_000)
        val raw = file.readBytes()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw.copyOfRange(0,12)))
        return cipher.doFinal(raw, 12, raw.size - 12)
    }
    fun save(metadata: JSONObject, wav: ByteArray) = synchronized(lock) {
        val id = metadata.getString("id")
        try { write(path(id,"audio"), wav); write(path(id,"meta"),metadata.toString().toByteArray()) }
        catch (error: Exception) { delete(id); throw error }
        prune()
        cleanup(app)
    }
    fun list(): List<JSONObject> = synchronized(lock) {
        prune()
        folder.listFiles()?.filter { it.extension == "meta" }?.sortedByDescending { it.lastModified() }
            ?.mapNotNull { try { JSONObject(String(read(it))) } catch (_:Exception) { null } } ?: emptyList()
    }
    fun audio(id: String): ByteArray = synchronized(lock) { prune(); read(path(id,"audio")) }
    fun mark(id: String, serverId: String) = synchronized(lock) {
        prune()
        val timestamp=path(id,"meta").lastModified()
        val meta = JSONObject(String(read(path(id,"meta"))))
        meta.put("server_record_id",serverId)
        write(path(id,"meta"),meta.toString().toByteArray())
        path(id,"meta").setLastModified(timestamp)
    }
    fun delete(id: String) = synchronized(lock) { path(id,"audio").delete(); path(id,"meta").delete(); Unit }
    private fun prune() {
        val cutoff = System.currentTimeMillis() - 24L * 60 * 60 * 1000
        val metas = folder.listFiles()?.filter { it.extension == "meta" }?.sortedByDescending { it.lastModified() } ?: emptyList()
        metas.forEachIndexed { i, file -> if(i >= 24 || file.lastModified() < cutoff) delete(file.nameWithoutExtension) }
        folder.listFiles()?.filter { (it.extension=="tmp" || it.extension=="audio") && it.lastModified()<cutoff }
            ?.forEach { it.delete() }
    }
}
