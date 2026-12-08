package com.mediazzhub.mh_computer_assistant.smartwatch

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat

/**
 * Universal Watch Companion Notification & Action Bridge.
 * Mirrors Start Voice, Stop/Interrupt, Emergency Stop, AI Replies, and
 * visible recording indicators to any paired smartwatch supporting Android notifications.
 */
object WatchCompanionBridge {
    const val CHANNEL_CONTROLS = "mh_watch_controls"
    const val CHANNEL_REPLIES = "mh_watch_replies"
    const val ACTION_START_VOICE = "com.mediazzhub.mh_assistant.WATCH_START_VOICE"
    const val ACTION_STOP_VOICE = "com.mediazzhub.mh_assistant.WATCH_STOP_VOICE"
    const val ACTION_EMERGENCY_STOP = "com.mediazzhub.mh_assistant.WATCH_EMERGENCY_STOP"

    private const val NOTIF_CONTROLS_ID = 7001
    private const val NOTIF_REPLY_ID = 7002

    var eventSink: ((Map<String, Any>) -> Unit)? = null

    fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val ctrl = NotificationChannel(
                CHANNEL_CONTROLS,
                "MH Watch Controls & Mic Indicator",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Quick voice controls & visible mic indicator for paired smartwatches"
            }
            val replies = NotificationChannel(
                CHANNEL_REPLIES,
                "MH AI Responses & Task Alerts",
                NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "AI replies and task updates mirrored to your smartwatch"
            }
            nm.createNotificationChannel(ctrl)
            nm.createNotificationChannel(replies)
        }
    }

    private fun actionPendingIntent(context: Context, action: String, reqCode: Int): PendingIntent {
        val intent = Intent(context, WatchActionReceiver::class.java).apply { this.action = action }
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0)
        return PendingIntent.getBroadcast(context, reqCode, intent, flags)
    }

    fun postWatchControlNotification(
        context: Context,
        watchName: String,
        isRecording: Boolean = false,
    ) {
        ensureChannels(context)
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val title = if (isRecording) {
            "MH Mic Active ($watchName)"
        } else {
            "MH Watch Ready: $watchName"
        }
        val text = if (isRecording) {
            "Visible indicator: Listening for voice command..."
        } else {
            "Tap an action on your watch to control MH Assistant"
        }
        val notif = NotificationCompat.Builder(context, CHANNEL_CONTROLS)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(title)
            .setContentText(text)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(
                android.R.drawable.ic_btn_speak_now,
                "Start Voice",
                actionPendingIntent(context, ACTION_START_VOICE, 101)
            )
            .addAction(
                android.R.drawable.ic_media_pause,
                "Stop AI",
                actionPendingIntent(context, ACTION_STOP_VOICE, 102)
            )
            .addAction(
                android.R.drawable.ic_delete,
                "Emergency Stop",
                actionPendingIntent(context, ACTION_EMERGENCY_STOP, 103)
            )
            .build()
        nm.notify(NOTIF_CONTROLS_ID, notif)
    }

    fun postWatchAiReply(context: Context, title: String, message: String) {
        ensureChannels(context)
        val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val notif = NotificationCompat.Builder(context, CHANNEL_REPLIES)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setAutoCancel(true)
            .addAction(
                android.R.drawable.ic_btn_speak_now,
                "Reply by Voice",
                actionPendingIntent(context, ACTION_START_VOICE, 104)
            )
            .build()
        nm.notify(NOTIF_REPLY_ID, notif)
    }
}

class WatchActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val actionType = when (intent.action) {
            WatchCompanionBridge.ACTION_START_VOICE -> "start_voice"
            WatchCompanionBridge.ACTION_STOP_VOICE -> "stop_voice"
            WatchCompanionBridge.ACTION_EMERGENCY_STOP -> "emergency_stop"
            else -> return
        }
        WatchCompanionBridge.eventSink?.invoke(
            mapOf(
                "type" to "watch_action",
                "action" to actionType,
                "timestamp" to System.currentTimeMillis(),
            )
        )
    }
}
