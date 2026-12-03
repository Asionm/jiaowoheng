package com.jiawoheng.jiawoheng_client

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.net.URL
import com.jiawoheng.jiawoheng_client.capture.CaptureBridge

/**
 * 主页主动性在原生侧唯一的入口：把问询时刻交给系统闹钟，并把通知点开的那一条带回应用。
 * 这里不读业务数据、不判断该问什么，全部规则仍由 API 决定。
 */
class MainActivity : FlutterActivity() {
    private val capture by lazy { CaptureBridge(this) }
    companion object {
        private const val CHANNEL = "jiawoheng/proactive"
        private const val UPDATER_CHANNEL = "jiawoheng/updater"
        private const val PERMISSION_REQUEST = 41
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "jiawoheng/life_capture")
            .setMethodCallHandler { call, result -> capture.handle(call, result) }
        ProactiveReminders.rememberPending(this, intent)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL)
            .setMethodCallHandler { call, result -> handle(call, result) }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, UPDATER_CHANNEL)
            .setMethodCallHandler { call, result -> handleUpdate(call, result) }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "jiawoheng/device")
            .setMethodCallHandler { call, result ->
                if (call.method == "isWatch") {
                    result.success(packageManager.hasSystemFeature(PackageManager.FEATURE_WATCH))
                } else {
                    result.notImplemented()
                }
            }
    }

    private fun handle(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "apply" -> {
                val reminders = call.argument<List<Map<String, Any?>>>("reminders") ?: emptyList()
                val exact = ProactiveReminders.exactAllowed(this)
                ProactiveReminders.apply(this, reminders)
                if (reminders.isNotEmpty() && ProactiveReminders.shouldAskPermission(this)) {
                    askNotifications()
                }
                result.success(
                    mapOf(
                        "notifications" to ProactiveReminders.notificationsAllowed(this),
                        "exact" to exact,
                    ),
                )
            }

            "takePendingInquiry" -> result.success(ProactiveReminders.takePending(this))
            else -> result.notImplemented()
        }
    }

    /** Android 13+ 需要运行时授权；被拒绝时主页照常，只是不再有系统入口。 */
    private fun askNotifications() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        val granted = checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        if (!granted) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), PERMISSION_REQUEST)
        }
    }

    /** 「关于」页的应用内更新：读本地版本号；下载放在后台线程，完成后回主线程应答并调起安装。 */
    private fun handleUpdate(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "appVersion" -> {
                val info = packageManager.getPackageInfo(packageName, 0)
                result.success(
                    mapOf(
                        "version" to info.versionName,
                        "build" to if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                            info.longVersionCode
                        } else {
                            @Suppress("DEPRECATION")
                            info.versionCode.toLong()
                        },
                    ),
                )
            }

            "downloadAndInstall" -> {
                val url = call.argument<String>("url")
                if (url.isNullOrEmpty()) {
                    result.error("INVALID_ARGUMENT", "缺少下载地址", null)
                    return
                }
                val target = File(cacheDir, "updates/jiawoheng-update.apk")
                Thread {
                    try {
                        UpdaterInstaller.download(this, URL(url), target)
                        runOnUiThread {
                            try {
                                UpdaterInstaller.install(this, target)
                                result.success(true)
                            } catch (error: Exception) {
                                result.error("INSTALL_FAILED", error.message ?: "无法调起安装", null)
                            }
                        }
                    } catch (error: Exception) {
                        runOnUiThread {
                            result.error("UPDATE_FAILED", error.message ?: "无法下载更新包", null)
                        }
                    }
                }.start()
            }

            else -> result.notImplemented()
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        ProactiveReminders.rememberPending(this, intent)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == CaptureBridge.REQUEST) capture.permissionsReturned()
    }

    override fun onStop() { capture.onBackground(); super.onStop() }
    override fun onDestroy() { capture.close(); super.onDestroy() }
}
