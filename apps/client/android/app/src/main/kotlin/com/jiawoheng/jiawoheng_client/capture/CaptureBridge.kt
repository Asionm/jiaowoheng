package com.jiawoheng.jiawoheng_client.capture

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorManager
import android.media.*
import android.os.Build
import android.os.SystemClock
import androidx.core.app.NotificationManagerCompat
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors
import java.util.concurrent.ExecutorService

/** OS permissions and local encrypted storage; no upload or automatic start. */
class CaptureBridge(private val activity: Activity) {
    companion object { const val REQUEST = 7204 }
    private val io = Executors.newSingleThreadExecutor()
    // A 45-second AudioTrack stream must not block clip listing, deletion or another upload read.
    private val playbackIo = Executors.newSingleThreadExecutor()
    private var pending: MethodChannel.Result? = null
    private var pendingOwner = ""
    private var minutes = 30
    @Volatile private var player: AudioTrack? = null
    @Volatile private var playGeneration = 0L
    @Volatile private var playbackOwner = ""
    @Volatile private var playbackClip = ""
    init { io.execute { try { ClipVault.cleanup(activity.applicationContext) } catch (_:Exception) {} } }
    private fun sensorPermission() = if (Build.VERSION.SDK_INT >= 36)
        "android.permission.health.READ_HEART_RATE" else Manifest.permission.BODY_SENSORS
    private fun capabilities(): Map<String,Any> {
        val sensors=activity.getSystemService(Activity.SENSOR_SERVICE) as SensorManager
        return mapOf("native" to true,
            "heart_sensor" to (sensors.getDefaultSensor(Sensor.TYPE_HEART_RATE)!=null),
            "microphone" to activity.packageManager.hasSystemFeature(PackageManager.FEATURE_MICROPHONE))
    }
    fun handle(call: MethodCall,result: MethodChannel.Result) {
        val owner=call.argument<String>("owner") ?: ""
        if(owner.isBlank()) { result.error("OWNER","请先登录账号",null); return }
        when(call.method) {
            "status" -> result.success(capabilities()+CaptureRuntime.snapshot(owner))
            "start" -> {
                val caps=capabilities()
                if(caps["heart_sensor"]!=true || caps["microphone"]!=true) {
                    result.error("UNSUPPORTED","本设备未提供可用的心率传感器或麦克风",null); return
                }
                if(call.argument<Boolean>("explicit_consent")!=true) {
                    result.error("CONSENT","需要先确认录音说明",null); return
                }
                if(pending!=null || CaptureRuntime.active) {
                    result.error("ACTIVE","已有记录正在启动或运行，请先暂停",null); return
                }
                stopPlayback()
                pending=result; pendingOwner=owner; minutes=(call.argument<Int>("minutes")?:0).coerceIn(0,60)
                val required=mutableListOf(Manifest.permission.RECORD_AUDIO,sensorPermission())
                if(Build.VERSION.SDK_INT>=33) required.add(Manifest.permission.POST_NOTIFICATIONS)
                val missing=required.filter { activity.checkSelfPermission(it)!=PackageManager.PERMISSION_GRANTED }
                if(missing.isEmpty()) permissionsReturned() else activity.requestPermissions(missing.toTypedArray(),REQUEST)
            }
            "stop" -> {
                pending?.error("CANCELLED","开启已取消",null); pending=null
                if(CaptureRuntime.owner==owner || pendingOwner==owner) activity.stopService(Intent(activity,LifeCaptureService::class.java))
                stopPlayback(); result.success(null)
            }
            "play" -> {
                if(CaptureRuntime.active) { result.error("ACTIVE","请先暂停录音再试听",null); return }
                stopPlayback()
                val ticket=playGeneration
                playbackOwner=owner; playbackClip=call.argument<String>("id")!!
                vault(call,result,owner,playbackIo) { v ->
                    val wav=v.audio(call.argument<String>("id")!!)
                    try {
                        if(ticket!=playGeneration) return@vault null
                        val track=AudioTrack.Builder().setAudioFormat(AudioFormat.Builder().setSampleRate(PcmWav.RATE)
                            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                            .setBufferSizeInBytes(8192).setTransferMode(AudioTrack.MODE_STREAM).build()
                        try {
                            synchronized(this) {
                                if(ticket!=playGeneration) { track.release(); return@vault null }
                                playbackOwner=owner; playbackClip=call.argument<String>("id")!!
                                player=track; track.play()
                            }
                            var offset=44
                            while(player===track && offset<wav.size) {
                                val n=track.write(wav,offset,minOf(4096,wav.size-offset))
                                if(n<=0) break
                                offset+=n
                            }
                            val drainUntil=SystemClock.elapsedRealtime()+2_000
                            while(player===track && track.playbackHeadPosition<(wav.size-44)/2 &&
                                SystemClock.elapsedRealtime()<drainUntil) Thread.sleep(20)
                        } catch(error:Exception) { if(player===track) throw error }
                        finally { if(player===track) stopPlayback() }
                    } finally { wav.fill(0) }
                    null
                }
            }
            "playbackPosition" -> {
                val position = synchronized(this) {
                    if(playbackOwner==owner && playbackClip==call.argument<String>("id"))
                        try { (player?.playbackHeadPosition?:0).toDouble()/PcmWav.RATE } catch (_:Exception) { 0.0 }
                    else 0.0
                }
                result.success(position)
            }
            "stopPlayback" -> {
                if(call.argument<String>("id")==null ||
                    (playbackOwner==owner && playbackClip==call.argument<String>("id"))) stopPlayback()
                result.success(null)
            }
            else -> vault(call,result,owner) { v -> when(call.method) {
                "listClips" -> v.list().map { meta -> meta.keys().asSequence().associateWith { key -> meta.get(key) } }
                "readClip" -> v.audio(call.argument<String>("id")!!)
                "deleteClip" -> { v.delete(call.argument<String>("id")!!); null }
                "markUploaded" -> { v.mark(call.argument<String>("id")!!,call.argument<String>("server_record_id")!!); null }
                else -> throw IllegalArgumentException("未知的记录操作")
            } }
        }
    }
    private fun vault(call:MethodCall,result:MethodChannel.Result,owner:String,executor:ExecutorService=io,block:(ClipVault)->Any?) {
        executor.execute {
            try {
                val value=block(ClipVault(activity.applicationContext,owner))
                activity.runOnUiThread { result.success(value) }
            } catch (_:Exception) { activity.runOnUiThread { result.error("LOCAL_FILE","无法读取或保存本地片段，可能已过期",null) } }
        }
    }
    fun permissionsReturned() {
        val reply=pending ?: return
        pending=null
        if(activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED ||
            activity.checkSelfPermission(sensorPermission())!=PackageManager.PERMISSION_GRANTED ||
            !NotificationManagerCompat.from(activity).areNotificationsEnabled()) {
            reply.error("PERMISSION","需要麦克风、心率与通知权限，尚未开始录音。可在系统设置中检查。",null); return
        }
        try {
            val intent=Intent(activity,LifeCaptureService::class.java).putExtra("owner",pendingOwner)
                .putExtra("explicit_consent",true).putExtra("minutes",minutes)
            if(Build.VERSION.SDK_INT>=26) activity.startForegroundService(intent) else activity.startService(intent)
            reply.success(null)
        } catch (_:Exception) { reply.error("START","系统未允许启动录音，请保持应用在前台后重试",null) }
    }
    fun onBackground() {
        // Restricted background sensor grants are deliberately not requested by this feature.
        if(Build.VERSION.SDK_INT>=33 && CaptureRuntime.active) {
            val permission=if(Build.VERSION.SDK_INT>=36) "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"
                else "android.permission.BODY_SENSORS_BACKGROUND"
            if(activity.checkSelfPermission(permission)!=PackageManager.PERMISSION_GRANTED) {
                CaptureRuntime.message="系统未授予后台心率权限，退到后台已暂停"
                activity.stopService(Intent(activity,LifeCaptureService::class.java))
            }
        }
        stopPlayback()
    }
    @Synchronized private fun stopPlayback() {
        playGeneration++
        val track=player; player=null; playbackOwner=""; playbackClip=""
        try { track?.pause(); track?.flush(); track?.release() } catch (_:Exception) {}
    }
    fun close() { pending?.error("CANCELLED","页面已关闭",null); pending=null; stopPlayback(); io.shutdown(); playbackIo.shutdown() }
}
