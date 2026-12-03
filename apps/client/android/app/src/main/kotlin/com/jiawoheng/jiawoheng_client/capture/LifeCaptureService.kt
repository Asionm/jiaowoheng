package com.jiawoheng.jiawoheng_client.capture

import android.app.*
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.*
import android.media.*
import android.os.*
import com.jiawoheng.jiawoheng_client.MainActivity
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.UUID
import kotlin.math.abs
import kotlin.math.sqrt

/** Process-local state only: a killed process never restarts recording. */
object CaptureRuntime {
    @Volatile var owner = ""
    @Volatile var active = false
    @Volatile var message = "尚未开启"
    @Volatile var bpm: Double? = null
    @Volatile var expiresAt = 0L
    fun snapshot(account: String): Map<String, Any?> = if (owner == account) mapOf(
        "active" to active, "message" to message, "bpm" to bpm, "expires_at" to expiresAt,
    ) else mapOf("active" to false, "message" to "尚未开启", "bpm" to null, "expires_at" to 0L)
}

/** Explicit-start, visible foreground capture until paused. No networking in this service. */
class LifeCaptureService : Service(), SensorEventListener {
    companion object {
        const val STOP = "life_capture.stop"
        private const val NOTIFICATION = 7201
        private const val CHANNEL = "life_capture"
    }
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var sensors: SensorManager
    private var recorder: AudioRecord? = null
    private var audioThread: Thread? = null
    private var wake: PowerManager.WakeLock? = null
    @Volatile private var running = false
    private val lock = Any()
    private val gate = HeartChangeGate()
    private val ring = PcmRing(PcmWav.RATE * 30)
    private var pending: ShortArray? = null
    private var pendingSize = 0
    private var trigger: HeartTrigger? = null
    private var triggerWall = 0L
    private var lastHeart = 0L
    private var movingUntil = 0L
    private var expiresMono = 0L
    private var renewWakeAt = 0L
    private var account = ""
    private val watchdog = object : Runnable {
        override fun run() {
            if (!running) return
            if (SystemClock.elapsedRealtime() >= expiresMono) {
                finish("本次记录已到时，请按需重新开启"); return
            }
            if (SystemClock.elapsedRealtime() - lastHeart > 30_000) {
                finish("心率信号中断，已暂停录音"); return
            }
            if(SystemClock.elapsedRealtime()>=renewWakeAt) {
                wake?.acquire(60*60_000L)
                renewWakeAt=SystemClock.elapsedRealtime()+30*60_000L
            }
            handler.postDelayed(this, 2_000)
        }
    }
    override fun onBind(intent: Intent?) = null
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP) { finish("已暂停，本地已保存片段仍可查看"); return START_NOT_STICKY }
        if (running) return START_NOT_STICKY
        account = intent?.getStringExtra("owner") ?: ""
        if (account.isBlank() || intent?.getBooleanExtra("explicit_consent", false) != true) {
            stopSelf(); return START_NOT_STICKY
        }
        CaptureRuntime.owner = account
        CaptureRuntime.message = "正在启动"
        try {
            val manager = getSystemService(NotificationManager::class.java)
            if (Build.VERSION.SDK_INT >= 26) manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "待办录音", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "开启期间持续显示，可随时暂停"; setSound(null,null)
                })
            val notification = notification()
            if (Build.VERSION.SDK_INT >= 30) {
                var types = ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                if (Build.VERSION.SDK_INT >= 34) types = types or ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH
                startForeground(NOTIFICATION, notification, types)
            } else startForeground(NOTIFICATION, notification)
            sensors = getSystemService(SENSOR_SERVICE) as SensorManager
            val heart = sensors.getDefaultSensor(Sensor.TYPE_HEART_RATE)
                ?: throw IllegalStateException("设备未提供心率传感器")
            if (!sensors.registerListener(this, heart, SensorManager.SENSOR_DELAY_NORMAL))
                throw IllegalStateException("无法订阅心率信号")
            sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)?.let {
                sensors.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL)
            }
            val minBuffer = AudioRecord.getMinBufferSize(PcmWav.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            require(minBuffer > 0) { "麦克风不支持 16kHz 录音" }
            val audio = AudioRecord(MediaRecorder.AudioSource.MIC, PcmWav.RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(minBuffer, 8192))
            recorder = audio
            check(audio.state == AudioRecord.STATE_INITIALIZED) { "麦克风初始化失败" }
            audio.startRecording()
            check(audio.recordingState == AudioRecord.RECORDSTATE_RECORDING) { "麦克风无法开始录音" }
            val minutes = intent.getIntExtra("minutes", 0).coerceIn(0,60)
            CaptureRuntime.expiresAt = if(minutes==0) 0 else System.currentTimeMillis() + minutes * 60_000L
            expiresMono = if(minutes==0) Long.MAX_VALUE else SystemClock.elapsedRealtime() + minutes * 60_000L
            wake = (getSystemService(POWER_SERVICE) as PowerManager).newWakeLock(
                PowerManager.PARTIAL_WAKE_LOCK, "jiawoheng:life_capture").apply {
                    setReferenceCounted(false); acquire(60*60_000L)
                }
            renewWakeAt=SystemClock.elapsedRealtime()+30*60_000L
            lastHeart = SystemClock.elapsedRealtime()
            running = true; CaptureRuntime.active = true
            CaptureRuntime.message = "录音中 · 等待稳定心率基线"
            audioThread = Thread({ record(audio) }, "life-capture-audio").apply { start() }
            handler.post(watchdog)
        } catch (_: SecurityException) { finish("权限不可用，已停止录音") }
        catch (error: Exception) { finish(error.message ?: "无法启动记录") }
        return START_NOT_STICKY
    }
    private fun notification(): Notification {
        val stop = PendingIntent.getService(this, 7202, Intent(this, LifeCaptureService::class.java).setAction(STOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val open = PendingIntent.getActivity(this, 7203, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        return builder.setSmallIcon(android.R.drawable.ic_btn_speak_now).setContentTitle("交我衡：正在录音")
            .setContentText("音频仅在本机缓存 · 点击暂停可立即停止")
            .setContentIntent(open).setOngoing(true).setVisibility(Notification.VISIBILITY_PRIVATE)
            .addAction(Notification.Action.Builder(null,"暂停录音",stop).build()).build()
    }
    private fun record(audio: AudioRecord) {
        val block = ShortArray(2048)
        try {
            while (running) {
                val n = audio.read(block, 0, block.size)
                if (n <= 0) { if (running) throw IllegalStateException("麦克风已中断"); break }
                var completed: Pair<ShortArray, HeartTrigger>? = null
                var wall = 0L
                synchronized(lock) {
                    if (running) {
                        ring.append(block,n)
                        pending?.let { buffer ->
                            val copied = minOf(n, buffer.size - pendingSize)
                            block.copyInto(buffer,pendingSize,0,copied); pendingSize += copied
                            if (pendingSize == buffer.size) {
                                completed = Pair(buffer,trigger!!); wall=triggerWall
                                pending=null; trigger=null; pendingSize=0
                            }
                        }
                    }
                }
                completed?.let { (samples, event) ->
                    // Stop waits for this thread before returning: no new file can appear after pause.
                    if (running) {
                        val wav = PcmWav.encode(samples)
                        try {
                            ClipVault(this,account).save(JSONObject().apply {
                                put("id",UUID.randomUUID().toString())
                                put("created_at",SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'",Locale.US).apply {
                                    timeZone=TimeZone.getTimeZone("UTC")
                                }.format(Date()))
                                // java.time.Instant requires API26; this APK also supports API24/25.
                                put("occurred_at",SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'",Locale.US).apply {
                                    timeZone=TimeZone.getTimeZone("UTC")
                                }.format(Date(wall)))
                                put("duration_seconds",samples.size.toDouble()/PcmWav.RATE)
                                put("baseline_bpm",event.baseline); put("peak_bpm",event.peak)
                                put("data_origin","user")
                            },wav)
                            CaptureRuntime.message="录音中 · 已保存待核对片段"
                        } finally { wav.fill(0) }
                    }
                    samples.fill(0)
                }
            }
        } catch (_: Exception) {
            if (running) handler.post { finish("录音或本地保存失败，已暂停") }
        } finally { block.fill(0) }
    }
    override fun onSensorChanged(event: SensorEvent) {
        if (!running) return
        val now = SystemClock.elapsedRealtime()
        if (event.sensor.type == Sensor.TYPE_ACCELEROMETER) {
            val v=event.values
            val norm=sqrt((v[0]*v[0]+v[1]*v[1]+v[2]*v[2]).toDouble())
            if (abs(norm-9.81)>1.5) movingUntil=now+10_000
            return
        }
        if (event.sensor.type != Sensor.TYPE_HEART_RATE || event.values.isEmpty()) return
        if(abs(now-event.timestamp/1_000_000)>10_000) return // Ignore stale batches after wake-up.
        val bpm=event.values[0].toDouble()
        val reliable=event.accuracy >= SensorManager.SENSOR_STATUS_ACCURACY_LOW && bpm.isFinite() && bpm>0 && bpm<=500
        if (reliable) { lastHeart=now; CaptureRuntime.bpm=bpm }
        val change=gate.sample(event.timestamp/1_000_000,bpm,reliable,now<movingUntil)
        if(CaptureRuntime.message=="录音中 · 等待稳定心率基线" || CaptureRuntime.message=="录音中 · 心率基线已建立")
            CaptureRuntime.message=if(gate.ready) "录音中 · 心率基线已建立" else "录音中 · 等待稳定心率基线"
        if(change==null) return
        synchronized(lock) {
            if (pending != null) return
            val before=ring.snapshot()
            pending=ShortArray(before.size+PcmWav.RATE*15).also { before.copyInto(it) }
            pendingSize=before.size; before.fill(0)
            trigger=change; triggerWall=System.currentTimeMillis()
            CaptureRuntime.message="录音中 · 正在截取变化附近的片段"
        }
    }
    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}
    private fun finish(reason: String) {
        CaptureRuntime.message=reason
        cleanup(); stopForeground(STOP_FOREGROUND_REMOVE); stopSelf()
    }
    private fun cleanup() {
        running=false; CaptureRuntime.active=false; CaptureRuntime.bpm=null
        handler.removeCallbacksAndMessages(null)
        if (::sensors.isInitialized) sensors.unregisterListener(this)
        try { recorder?.stop() } catch (_:Exception) {}
        audioThread?.join(2_000)
        // Never release AudioRecord while a reader still uses it.
        if (audioThread?.isAlive != true) { recorder?.release(); recorder=null }
        synchronized(lock) { ring.clear(); pending?.fill(0); pending=null; trigger=null }
        gate.reset()
        wake?.let { if(it.isHeld) it.release() }; wake=null
    }
    override fun onDestroy() {
        if(CaptureRuntime.message.startsWith("录音中") || CaptureRuntime.message=="正在启动")
            CaptureRuntime.message="已暂停，本地已保存片段仍可查看"
        cleanup(); super.onDestroy()
    }
    override fun onTaskRemoved(rootIntent: Intent?) { finish("应用已关闭，录音已停止") }
}
