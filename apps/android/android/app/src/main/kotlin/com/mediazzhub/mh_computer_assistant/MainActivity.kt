package com.mediazzhub.mh_computer_assistant

import android.Manifest
import android.app.Activity
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.provider.OpenableColumns
import java.io.File
import java.io.FileOutputStream
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val btChannel = "com.mediazzhub.mh_assistant/bluetooth"
    private val siyaChannel = "com.mediazzhub.mh_assistant/siya"
    private val siyaEventsChannel = "com.mediazzhub.mh_assistant/siya_events"

    private val mainHandler = Handler(Looper.getMainLooper())
    private var siyaEventSink: EventChannel.EventSink? = null
    private var pendingFileResult: MethodChannel.Result? = null
    private val reqPickFile = 2050

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.getBooleanExtra("siya_wake", false)) {
            val cmd = intent.getStringExtra("siya_command") ?: ""
            mainHandler.post {
                siyaEventSink?.success(mapOf("wake" to true, "command" to cmd))
            }
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 2002 || requestCode == 2003) {
            ensureSiyaAutoStarted(requestIfMissing = false)
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == reqPickFile) {
            val cb = pendingFileResult
            pendingFileResult = null
            if (cb == null) return
            if (resultCode != Activity.RESULT_OK || data?.data == null) {
                cb.success(null)
                return
            }
            val uri = data.data!!
            try {
                var fileName = "transfer_file"
                contentResolver.query(uri, null, null, null, null)?.use { c ->
                    val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (c.moveToFirst() && idx >= 0) {
                        fileName = c.getString(idx) ?: fileName
                    }
                }
                val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                if (bytes == null || bytes.isEmpty()) {
                    cb.success(null)
                } else {
                    cb.success(mapOf("name" to fileName, "bytes" to bytes))
                }
            } catch (_: Exception) {
                cb.success(null)
            }
        }
    }

    private fun ensureSiyaAutoStarted(requestIfMissing: Boolean): Boolean {
        val sp = getSharedPreferences("mh_siya_prefs", Context.MODE_PRIVATE)
        if (sp.getBoolean("user_disabled", false)) {
            return false
        }
        val hasMic = ContextCompat.checkSelfPermission(
            this,
            Manifest.permission.RECORD_AUDIO
        ) == PackageManager.PERMISSION_GRANTED
        if (!hasMic) {
            if (requestIfMissing) {
                val perms = mutableListOf(
                    Manifest.permission.RECORD_AUDIO,
                    Manifest.permission.READ_CONTACTS,
                    Manifest.permission.CALL_PHONE
                )
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    perms.add(Manifest.permission.POST_NOTIFICATIONS)
                }
                ActivityCompat.requestPermissions(this, perms.toTypedArray(), 2002)
            }
            return false
        }
        if (!SiyaWakeService.isRunning) {
            val svcIntent = Intent(this, SiyaWakeService::class.java)
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    startForegroundService(svcIntent)
                } else {
                    startService(svcIntent)
                }
            } catch (_: Exception) {
                return false
            }
        }
        return true
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        SiyaWakeBridge.onWakeTriggered = { cmd ->
            mainHandler.post {
                siyaEventSink?.success(mapOf("wake" to true, "command" to cmd))
            }
        }

        EventChannel(flutterEngine.dartExecutor.binaryMessenger, siyaEventsChannel)
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    siyaEventSink = events
                }

                override fun onCancel(arguments: Any?) {
                    siyaEventSink = null
                }
            })

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, siyaChannel)
            .setMethodCallHandler { call, result ->
                val sp = getSharedPreferences("mh_siya_prefs", Context.MODE_PRIVATE)
                when (call.method) {
                    "startSiyaWake" -> {
                        sp.edit().putBoolean("user_disabled", false).apply()
                        result.success(ensureSiyaAutoStarted(requestIfMissing = true))
                    }
                    "stopSiyaWake" -> {
                        sp.edit().putBoolean("user_disabled", true).apply()
                        stopService(Intent(this, SiyaWakeService::class.java))
                        result.success(true)
                    }
                    "isSiyaWakeRunning" -> {
                        result.success(SiyaWakeService.isRunning)
                    }
                    "pauseWakeForMic" -> {
                        if (SiyaWakeService.isRunning) {
                            startService(Intent(this, SiyaWakeService::class.java).setAction("PAUSE_WAKE"))
                        }
                        result.success(true)
                    }
                    "resumeWakeForMic" -> {
                        if (SiyaWakeService.isRunning) {
                            startService(Intent(this, SiyaWakeService::class.java).setAction("RESUME_WAKE"))
                        }
                        result.success(true)
                    }
                    "consumePendingWake" -> {
                        val cmd = SiyaWakeBridge.pendingWakeCommand
                        SiyaWakeBridge.pendingWakeCommand = null
                        result.success(cmd)
                    }
                    "tryLocalMobileCommand" -> {
                        val cmd = call.argument<String>("command") ?: ""
                        val (handled, reply) = SiyaMobileOperator.tryExecute(this, cmd)
                        result.success(mapOf("handled" to handled, "reply" to reply))
                    }
                    "setPreferredLanguage" -> {
                        val lang = call.argument<String>("language") ?: "Hinglish"
                        sp.edit().putString("preferred_language", lang).apply()
                        result.success(true)
                    }
                    else -> result.notImplemented()
                }
            }

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, btChannel)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "getMicSource" -> {
                        try {
                            val am = getSystemService(Context.AUDIO_SERVICE) as? AudioManager
                            var source = "phone"
                            var deviceName = "Phone Mic"
                            if (am != null) {
                                if (am.isBluetoothScoOn) {
                                    source = "bluetooth"
                                    deviceName = "Bluetooth Mic"
                                } else {
                                    val inputs = am.getDevices(AudioManager.GET_DEVICES_INPUTS)
                                    val btDev = inputs.firstOrNull {
                                        it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                                            it.type == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP ||
                                            (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && it.type == AudioDeviceInfo.TYPE_BLE_HEADSET)
                                    }
                                    if (btDev != null) {
                                        source = "bluetooth"
                                        deviceName = btDev.productName?.toString() ?: "Bluetooth Mic"
                                    }
                                }
                            }
                            result.success(mapOf("source" to source, "deviceName" to deviceName))
                        } catch (_: Exception) {
                            result.success(mapOf("source" to "phone", "deviceName" to "Phone Mic"))
                        }
                    }
                    "loadChatHistory" -> {
                        val sp = getSharedPreferences("mh_voice_chat", Context.MODE_PRIVATE)
                        result.success(sp.getString("history_v1", "[]") ?: "[]")
                    }
                    "saveChatHistory" -> {
                        val data = call.argument<String>("data") ?: "[]"
                        val sp = getSharedPreferences("mh_voice_chat", Context.MODE_PRIVATE)
                        sp.edit().putString("history_v1", data).apply()
                        result.success(true)
                    }
                    "pickFileForTransfer" -> {
                        pendingFileResult = result
                        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                            addCategory(Intent.CATEGORY_OPENABLE)
                            type = "*/*"
                        }
                        startActivityForResult(intent, reqPickFile)
                    }
                    "saveReceivedFile" -> {
                        val name = call.argument<String>("name") ?: "received_file.bin"
                        val bytes = call.argument<ByteArray>("bytes")
                        if (bytes == null) {
                            result.error("INVALID_ARGS", "Missing file bytes", null)
                        } else {
                            try {
                                val savedPath = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                                    val values = ContentValues().apply {
                                        put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                                        put(MediaStore.MediaColumns.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/MH-Transfers")
                                    }
                                    val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                                        ?: throw IllegalStateException("MediaStore insert failed")
                                    contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                                    "Downloads/MH-Transfers/$name"
                                } else {
                                    @Suppress("DEPRECATION")
                                    val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "MH-Transfers")
                                    if (!dir.exists()) dir.mkdirs()
                                    val outFile = File(dir, name)
                                    FileOutputStream(outFile).use { it.write(bytes) }
                                    outFile.absolutePath
                                }
                                result.success(savedPath)
                            } catch (e: Exception) {
                                result.error("SAVE_FAILED", e.message ?: "Failed to save file", null)
                            }
                        }
                    }
                    else -> result.notImplemented()
                }
            }
    }
}
