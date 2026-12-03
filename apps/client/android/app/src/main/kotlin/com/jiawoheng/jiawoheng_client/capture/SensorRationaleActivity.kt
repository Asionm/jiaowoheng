package com.jiawoheng.jiawoheng_client.capture

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle

/** Android 16 health permission usage entry; opening this never starts capture. */
class SensorRationaleActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        AlertDialog.Builder(this).setTitle("录音与心率权限")
            .setMessage("仅在你主动开启录音期间读取心率，用持续变化定位待核对录音。" +
                "这不是医学诊断，也不能判断事情的重要性。录音期间持续显示通知，可随时暂停。" +
                "音频加密保存在本机，最长24小时；逐段确认后才上传当前服务器转写。" +
                "本功能不请求受限制的后台心率权限，新系统退到后台可能暂停。")
            .setPositiveButton("知道了") { _, _ -> finish() }.setOnCancelListener { finish() }.show()
    }
}
