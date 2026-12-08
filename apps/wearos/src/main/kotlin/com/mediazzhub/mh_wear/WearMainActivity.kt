package com.mediazzhub.mh_wear

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.speech.RecognizerIntent
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.android.gms.wearable.Wearable

class WearMainActivity : Activity() {
    private lateinit var statusView: TextView
    private val reqSpeech = 3001

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = ScrollView(this)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 28, 24, 28)
        }
        val title = TextView(this).apply {
            text = "MH Assistant"
            textSize = 16f
        }
        statusView = TextView(this).apply {
            text = "Connected to Phone Bridge"
            textSize = 12f
        }
        val voiceBtn = Button(this).apply {
            text = "Voice Command"
            setOnClickListener { startWatchVoice() }
        }
        val stopBtn = Button(this).apply {
            text = "Stop / Interrupt"
            setOnClickListener { sendToPhone("/mh/interrupt", "stop") }
        }
        val emergBtn = Button(this).apply {
            text = "Emergency Stop"
            setOnClickListener { sendToPhone("/mh/emergency_stop", "cancel") }
        }
        col.addView(title)
        col.addView(statusView)
        col.addView(voiceBtn)
        col.addView(stopBtn)
        col.addView(emergBtn)
        root.addView(col)
        setContentView(root)
    }

    private fun startWatchVoice() {
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_PROMPT, "Speak MH command...")
        }
        startActivityForResult(intent, reqSpeech)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == reqSpeech && resultCode == RESULT_OK) {
            val text = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull() ?: return
            statusView.text = "Sent: $text"
            sendToPhone("/mh/voice_command", text)
        }
    }

    private fun sendToPhone(path: String, payload: String) {
        Wearable.getNodeClient(this).connectedNodes.addOnSuccessListener { nodes ->
            for (node in nodes) {
                Wearable.getMessageClient(this).sendMessage(node.id, path, payload.toByteArray())
            }
        }
    }
}
