package com.jiawoheng.jiawoheng_client

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject

/**
 * 每日三问在应用外的入口：把客户端给的时刻交给系统闹钟，到点发一条普通通知。
 *
 * 这里没有业务规则，也不写任何数据：通知只负责"该问了"，回答仍要在应用内明确作出。
 * 灵动岛是 iOS 的形态，Android 侧对应的是通知栏 + 系统闹钟；iPhone 本轮不交付。
 */
object ProactiveReminders {
    const val CHANNEL_ID = "jiawoheng_inquiries"
    const val EXTRA_INQUIRY = "jiawoheng.extra.INQUIRY_ID"
    const val ACTION_INQUIRY = "jiawoheng.action.INQUIRY"
    private const val PREFS = "jiawoheng_proactive"
    private const val KEY_REMINDERS = "reminders"
    private const val KEY_PENDING = "pending_inquiry"
    private const val KEY_ASKED = "permission_asked"
    private const val FALLBACK_WINDOW_MILLIS = 15 * 60 * 1000L

    private fun prefs(context: Context): SharedPreferences =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun manager(context: Context): NotificationManager? =
        context.getSystemService(NotificationManager::class.java)

    private fun alarms(context: Context): AlarmManager? =
        context.getSystemService(AlarmManager::class.java)

    private fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val notificationManager = manager(context) ?: return
        if (notificationManager.getNotificationChannel(CHANNEL_ID) != null) return
        val channel = NotificationChannel(
            CHANNEL_ID,
            "每日三问",
            NotificationManager.IMPORTANCE_DEFAULT,
        ).apply {
            description = "按你自己留下记录的时间点，提醒你回来答一句"
            setShowBadge(false)
        }
        notificationManager.createNotificationChannel(channel)
    }

    fun notificationsAllowed(context: Context): Boolean =
        manager(context)?.areNotificationsEnabled() ?: false

    /** 授权弹窗只在第一次确实有提醒要挂时出现，被拒之后不再反复打扰。 */
    fun shouldAskPermission(context: Context): Boolean {
        val values = prefs(context)
        if (values.getBoolean(KEY_ASKED, false)) return false
        values.edit().putBoolean(KEY_ASKED, true).apply()
        return true
    }

    /** 系统设置里的"闹钟和提醒"授权；未授予时退化成 15 分钟窗口，不谎报成准点。 */
    fun exactAllowed(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return true
        return runCatching { alarms(context)?.canScheduleExactAlarms() ?: false }.getOrDefault(false)
    }

    /**
     * 用客户端本轮的问询整体覆盖已登记的提醒：已回答、先不用和已过点的都不再提醒。
     * reminders 每项形如 {id: String, question: String, at: Long(UTC 毫秒)}。
     */
    fun apply(context: Context, reminders: List<Map<String, Any?>>) {
        val wanted = reminders.mapNotNull { row ->
            val id = row["id"] as? String ?: return@mapNotNull null
            val at = (row["at"] as? Number)?.toLong() ?: return@mapNotNull null
            val question = row["question"] as? String ?: return@mapNotNull null
            Reminder(id, question, at)
        }.filter { it.at > System.currentTimeMillis() }.distinctBy { it.id }
        val alarmManager = alarms(context)
        // 先整体清掉上一轮登记的闹钟，再挂本轮的：换时区、改偏好、回答完都能立即静默。
        stored(context).forEach { cancel(context, alarmManager, it) }
        wanted.forEach { schedule(context, alarmManager, it) }
        val payload = JSONArray()
        wanted.forEach { row ->
            payload.put(
                JSONObject()
                    .put("id", row.id)
                    .put("question", row.question)
                    .put("at", row.at),
            )
        }
        prefs(context).edit().putString(KEY_REMINDERS, payload.toString()).apply()
    }

    private data class Reminder(val id: String, val question: String, val at: Long)

    private fun stored(context: Context): List<Reminder> {
        val raw = prefs(context).getString(KEY_REMINDERS, null) ?: return emptyList()
        return runCatching {
            val array = JSONArray(raw)
            (0 until array.length()).map { index ->
                val row = array.getJSONObject(index)
                Reminder(row.getString("id"), row.getString("question"), row.getLong("at"))
            }
        }.getOrDefault(emptyList())
    }

    private fun requestCode(id: String): Int = id.hashCode()

    private fun pendingFlags(): Int {
        var flags = PendingIntent.FLAG_UPDATE_CURRENT
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
            flags = flags or PendingIntent.FLAG_IMMUTABLE
        }
        return flags
    }

    private fun alarmIntent(context: Context, row: Reminder): PendingIntent {
        val intent = Intent(context, ProactiveReceiver::class.java)
            .setAction(ACTION_INQUIRY)
            .putExtra(EXTRA_INQUIRY, row.id)
            .putExtra("question", row.question)
        return PendingIntent.getBroadcast(context, requestCode(row.id), intent, pendingFlags())
    }

    private fun schedule(context: Context, alarmManager: AlarmManager?, row: Reminder) {
        if (alarmManager == null) return
        val pending = alarmIntent(context, row)
        val relaxed = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && !exactAllowed(context)
        when {
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !relaxed ->
                alarmManager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, row.at, pending)

            relaxed -> alarmManager.setWindow(
                AlarmManager.RTC_WAKEUP,
                row.at,
                FALLBACK_WINDOW_MILLIS,
                pending,
            )

            else -> alarmManager.set(AlarmManager.RTC_WAKEUP, row.at, pending)
        }
    }

    private fun cancel(context: Context, alarmManager: AlarmManager?, row: Reminder) {
        // 与 schedule 用同一份 Intent 与 requestCode，才能真的取消掉这个闹钟。
        val pending = alarmIntent(context, row)
        alarmManager?.cancel(pending)
        manager(context)?.cancel(requestCode(row.id))
    }

    /** 开机或应用更新后按本地登记的清单重挂闹钟；已经过点的不补发。 */
    fun rescheduleStored(context: Context) {
        val alarmManager = alarms(context) ?: return
        val now = System.currentTimeMillis()
        stored(context).filter { it.at > now }.forEach { schedule(context, alarmManager, it) }
    }

    fun rememberPending(context: Context, intent: Intent?) {
        val id = intent?.getStringExtra(EXTRA_INQUIRY) ?: return
        prefs(context).edit().putString(KEY_PENDING, id).apply()
    }

    /** 取回并清空由通知打开的那一条；只在主页下一次读取时消费。 */
    fun takePending(context: Context): String? {
        val id = prefs(context).getString(KEY_PENDING, null) ?: return null
        prefs(context).edit().remove(KEY_PENDING).apply()
        return id
    }

    fun show(context: Context, id: String, question: String) {
        ensureChannel(context)
        val notificationManager = manager(context) ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            !notificationsAllowed(context)
        ) {
            // 未授权时不假装送达：主页和 worker 照常，只是不再有系统入口。
            return
        }
        val launch = Intent(context, MainActivity::class.java)
            .putExtra(EXTRA_INQUIRY, id)
            .addFlags(
                Intent.FLAG_ACTIVITY_NEW_TASK or
                    Intent.FLAG_ACTIVITY_CLEAR_TOP or
                    Intent.FLAG_ACTIVITY_SINGLE_TOP,
            )
        val contentIntent = PendingIntent.getActivity(
            context,
            requestCode(id),
            launch,
            pendingFlags(),
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(context, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context)
        }
        // 锁屏只露出"有一句想问你"，正文回到应用里再展开。
        val locked = (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(context, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context)
        })
            .setSmallIcon(R.drawable.brand_icon)
            .setContentTitle("交我衡想问你一句")
            .build()
        val notification = builder
            .setSmallIcon(R.drawable.brand_icon)
            .setContentTitle("交我衡想问你一句")
            .setContentText(question)
            .setStyle(Notification.BigTextStyle().bigText(question))
            .setContentIntent(contentIntent)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setPublicVersion(locked)
            .build()
        notificationManager.notify(requestCode(id), notification)
    }
}

/** 闹钟到点与开机重挂的接收入口。 */
class ProactiveReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            ProactiveReminders.ACTION_INQUIRY -> {
                val id = intent.getStringExtra(ProactiveReminders.EXTRA_INQUIRY) ?: return
                ProactiveReminders.show(context, id, intent.getStringExtra("question") ?: "")
            }

            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED,
            -> ProactiveReminders.rescheduleStored(context)
        }
    }
}
