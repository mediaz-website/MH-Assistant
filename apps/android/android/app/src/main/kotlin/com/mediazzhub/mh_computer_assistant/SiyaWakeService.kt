package com.mediazzhub.mh_computer_assistant

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import java.util.Locale
import kotlin.concurrent.thread
import kotlin.math.sqrt

object SiyaWakeBridge {
    @Volatile
    var pendingWakeCommand: String? = null
    var onWakeTriggered: ((String) -> Unit)? = null
}

/**
 * Silent, always-on Siri-style background listener for "Hello Siya" / "Siya".
 * Uses a low-CPU AudioRecord VAD loop (zero beeps, zero on/off cycling) and
 * only invokes SpeechRecognizer when speech is detected.
 */
class SiyaWakeService : Service(), TextToSpeech.OnInitListener {
    companion object {
        @Volatile
        var isRunning: Boolean = false
        private const val CHANNEL_ID = "siya_wake_silent_v2"
        private const val NOTIF_ID = 4201
        private const val WAKE_NOTIF_ID = 4203
    }

    private val handler = Handler(Looper.getMainLooper())
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false

    @Volatile
    private var pausedForForegroundMic = false

    @Volatile
    private var recognizerActive = false

    @Volatile
    private var vadStopRequested = false
    private var vadThread: Thread? = null
    private var lastWakeAtMs: Long = 0L
    private var partialDebounceRunnable: Runnable? = null

    override fun onCreate() {
        super.onCreate()
        isRunning = true
        tts = TextToSpeech(this, this)
        createNotificationChannel()
        startForeground(NOTIF_ID, buildNotification())
        startVadLoop()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            "PAUSE_WAKE" -> {
                pausedForForegroundMic = true
                stopVadLoop()
                handler.post { stopRecognizer() }
            }
            "RESUME_WAKE" -> {
                pausedForForegroundMic = false
                startVadLoop()
            }
        }
        return START_STICKY
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        val sp = getSharedPreferences("mh_siya_prefs", Context.MODE_PRIVATE)
        if (!sp.getBoolean("user_disabled", false)) {
            val restartIntent = Intent(applicationContext, SiyaWakeService::class.java)
            val pi = PendingIntent.getService(
                applicationContext,
                4202,
                restartIntent,
                PendingIntent.FLAG_ONE_SHOT or PendingIntent.FLAG_IMMUTABLE
            )
            val am = getSystemService(Context.ALARM_SERVICE) as? AlarmManager
            am?.set(AlarmManager.ELAPSED_REALTIME, SystemClock.elapsedRealtime() + 600, pi)
        }
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        isRunning = false
        stopVadLoop()
        handler.removeCallbacksAndMessages(null)
        stopRecognizer()
        tts?.stop()
        tts?.shutdown()
        tts = null
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onInit(status: Int) {
        ttsReady = (status == TextToSpeech.SUCCESS)
        if (ttsReady) {
            applyNaturalVoice()
        }
    }

    private fun preferredLanguage(): String {
        val sp = getSharedPreferences("mh_siya_prefs", Context.MODE_PRIVATE)
        return sp.getString("preferred_language", "Hinglish") ?: "Hinglish"
    }

    private fun applyNaturalVoice() {
        val t = tts ?: return
        val langPref = preferredLanguage()
        val targetLocale = if (langPref.equals("Hindi", ignoreCase = true)) {
            Locale("hi", "IN")
        } else {
            Locale("en", "IN")
        }
        t.language = targetLocale
        t.setSpeechRate(0.96f)
        t.setPitch(1.04f)
        try {
            val best = t.voices?.firstOrNull { v ->
                v.locale.language == targetLocale.language &&
                    v.locale.country == "IN" &&
                    v.quality >= android.speech.tts.Voice.QUALITY_HIGH
            }
            if (best != null) {
                t.voice = best
            }
        } catch (_: Exception) {}
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val ch = NotificationChannel(
                CHANNEL_ID,
                "Siya Voice Wake",
                NotificationManager.IMPORTANCE_MIN
            ).apply {
                description = "Silent background listener for Hello Siya"
                setSound(null, null)
                enableVibration(false)
                setShowBadge(false)
            }
            nm.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(): Notification {
        val launchIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
        }
        val pi = PendingIntent.getActivity(
            this,
            0,
            launchIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Siya Ready")
            .setContentText("Say 'Hello Siya' or 'Siya'")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setSilent(true)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setContentIntent(pi)
            .build()
    }

    @SuppressLint("MissingPermission")
    private fun startVadLoop() {
        if (vadThread?.isAlive == true || pausedForForegroundMic || !isRunning) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            return
        }
        vadStopRequested = false
        vadThread = thread(start = true, name = "SiyaVadThread") {
            val sampleRate = 16000
            val minBuf = AudioRecord.getMinBufferSize(
                sampleRate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT
            )
            val bufSize = maxOf(minBuf, 2048)
            val shortBuf = ShortArray(1024)
            var recorder: AudioRecord? = null
            try {
                recorder = AudioRecord(
                    MediaRecorder.AudioSource.VOICE_RECOGNITION,
                    sampleRate,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    bufSize
                )
                if (recorder.state != AudioRecord.STATE_INITIALIZED) {
                    recorder.release()
                    return@thread
                }
                recorder.startRecording()
                var speechFrames = 0
                while (!vadStopRequested && isRunning && !pausedForForegroundMic) {
                    if (recognizerActive) {
                        Thread.sleep(150)
                        continue
                    }
                    val read = recorder?.read(shortBuf, 0, shortBuf.size) ?: 0
                    if (read > 0) {
                        var sum = 0.0
                        for (i in 0 until read) {
                            val s = shortBuf[i].toDouble()
                            sum += s * s
                        }
                        val rms = sqrt(sum / read)
                        if (rms > 850.0) {
                            speechFrames++
                            if (speechFrames >= 2) {
                                speechFrames = 0
                                // Pause AudioRecord while SpeechRecognizer captures the phrase.
                                try {
                                    recorder?.stop()
                                    recorder?.release()
                                } catch (_: Exception) {}
                                recorder = null
                                handler.post { startSpeechCheck() }
                                break
                            }
                        } else {
                            speechFrames = 0
                        }
                    } else {
                        Thread.sleep(80)
                    }
                }
            } catch (_: Exception) {
            } finally {
                try {
                    recorder?.stop()
                    recorder?.release()
                } catch (_: Exception) {}
            }
        }
    }

    private fun stopVadLoop() {
        vadStopRequested = true
        vadThread?.interrupt()
        vadThread = null
    }

    private fun stopRecognizer() {
        partialDebounceRunnable?.let { handler.removeCallbacks(it) }
        partialDebounceRunnable = null
        recognizerActive = false
        try {
            recognizer?.stopListening()
            recognizer?.destroy()
        } catch (_: Exception) {
        } finally {
            recognizer = null
        }
    }

    private fun resumeVadAfter(delayMs: Long) {
        if (!isRunning || pausedForForegroundMic) return
        handler.postDelayed({ startVadLoop() }, delayMs)
    }

    private fun startSpeechCheck() {
        if (!isRunning || pausedForForegroundMic || recognizerActive) return
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            resumeVadAfter(2000)
            return
        }
        stopRecognizer()
        recognizerActive = true
        try {
            val sr = SpeechRecognizer.createSpeechRecognizer(this)
            recognizer = sr
            sr.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onEvent(eventType: Int, params: Bundle?) {}

                override fun onError(error: Int) {
                    stopRecognizer()
                    resumeVadAfter(400)
                }

                override fun onPartialResults(partialResults: Bundle?) {
                    val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val text = matches?.firstOrNull()?.trim() ?: return
                    if (containsWakePhrase(text)) {
                        partialDebounceRunnable?.let { handler.removeCallbacks(it) }
                        val r = Runnable {
                            handleWakePhrase(text)
                        }
                        partialDebounceRunnable = r
                        handler.postDelayed(r, 900)
                    }
                }

                override fun onResults(results: Bundle?) {
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val text = matches?.firstOrNull()?.trim() ?: ""
                    if (containsWakePhrase(text)) {
                        handleWakePhrase(text)
                    } else {
                        stopRecognizer()
                        resumeVadAfter(250)
                    }
                }
            })

            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "en-IN")
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 1500L)
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 1200L)
            }
            sr.startListening(intent)
        } catch (_: Exception) {
            stopRecognizer()
            resumeVadAfter(1000)
        }
    }

    private fun containsWakePhrase(raw: String): Boolean {
        val low = raw.lowercase(Locale.ROOT)
        return Regex("(hello\\s+siya|hello\\s+sia|hello\\s+shiya|siya|sia|shiya|हेलो\\s+सिया|सिया)").containsMatchIn(low)
    }

    private fun speakNaturally(text: String, utteranceId: String) {
        if (!ttsReady || text.isBlank()) return
        applyNaturalVoice()
        tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, utteranceId)
    }

    private fun handleWakePhrase(raw: String) {
        val low = raw.lowercase(Locale.ROOT)
        val wakeRegex = Regex("(hello\\s+siya|hello\\s+sia|hello\\s+shiya|siya|sia|shiya|हेलो\\s+सिया|सिया)")
        val match = wakeRegex.find(low) ?: return
        val trailing = low.substring(match.range.last + 1).trim()

        val now = System.currentTimeMillis()
        if (now - lastWakeAtMs < 2500L) return
        lastWakeAtMs = now

        stopRecognizer()

        // 1. Offline/local phone command (open app, call, battery, time, flashlight, volume).
        if (trailing.isNotEmpty()) {
            val (handledLocally, spokenReply) = SiyaMobileOperator.tryExecute(this, trailing)
            if (handledLocally) {
                if (spokenReply.isNotEmpty()) {
                    speakNaturally(spokenReply, "siya_local_reply")
                }
                resumeVadAfter(2500)
                return
            }
        }

        // 2. Wake reply in user's selected language.
        if (trailing.isEmpty()) {
            val lang = preferredLanguage()
            val greeting = when {
                lang.equals("Hindi", ignoreCase = true) -> "जी बोलिए, मैं सुन रही हूँ।"
                lang.equals("English", ignoreCase = true) -> "Hello! I am listening."
                else -> "Haan boliye, main sun rahi hoon."
            }
            speakNaturally(greeting, "siya_wake_reply")
        }

        SiyaWakeBridge.pendingWakeCommand = trailing
        SiyaWakeBridge.onWakeTriggered?.invoke(trailing)

        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT
            putExtra("siya_wake", true)
            putExtra("siya_command", trailing)
        }
        try {
            startActivity(openIntent)
        } catch (_: Exception) {}

        // If background activity launch was blocked by OEM ROM without overlay permission, post tap-to-open notification.
        if (!Settings.canDrawOverlays(this)) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
            val pi = PendingIntent.getActivity(
                this,
                4204,
                openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val n = NotificationCompat.Builder(this, CHANNEL_ID)
                .setContentTitle("Siya Listening")
                .setContentText("Tap to open MH Assistant")
                .setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setAutoCancel(true)
                .setContentIntent(pi)
                .build()
            nm?.notify(WAKE_NOTIF_ID, n)
        }

        resumeVadAfter(4000)
    }
}
