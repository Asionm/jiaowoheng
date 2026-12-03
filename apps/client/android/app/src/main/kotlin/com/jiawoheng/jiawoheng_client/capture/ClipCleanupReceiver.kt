package com.jiawoheng.jiawoheng_client.capture

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Deletes expired files only. It never starts sensors, recording or network traffic. */
class ClipCleanupReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) { ClipVault.cleanup(context) }
}
