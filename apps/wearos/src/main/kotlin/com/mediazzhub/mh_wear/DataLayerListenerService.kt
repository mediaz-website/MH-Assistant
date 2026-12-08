package com.mediazzhub.mh_wear

import android.content.Intent
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService

class DataLayerListenerService : WearableListenerService() {
    override fun onMessageReceived(messageEvent: MessageEvent) {
        if (messageEvent.path == "/mh/ai_reply" || messageEvent.path == "/mh/task_status") {
            val reply = String(messageEvent.data, Charsets.UTF_8)
            val launch = Intent(this, WearMainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                putExtra("ai_reply", reply)
            }
            startActivity(launch)
        }
    }
}
