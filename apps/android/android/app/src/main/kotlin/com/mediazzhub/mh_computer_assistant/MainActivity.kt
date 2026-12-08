package com.mediazzhub.mh_computer_assistant

import android.Manifest
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Build
import android.provider.Settings
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val btChannel = "com.mediazzhub.mh_assistant/bluetooth"

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, btChannel)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "getDevices" -> {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                            ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT)
                            != PackageManager.PERMISSION_GRANTED
                        ) {
                            ActivityCompat.requestPermissions(
                                this,
                                arrayOf(
                                    Manifest.permission.BLUETOOTH_CONNECT,
                                    Manifest.permission.BLUETOOTH_SCAN
                                ),
                                2001
                            )
                            result.success(
                                mapOf(
                                    "enabled" to false,
                                    "permissionRequired" to true,
                                    "scoOn" to false,
                                    "devices" to emptyList<Map<String, Any>>()
                                )
                            )
                            return@setMethodCallHandler
                        }
                        try {
                            val bm = getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
                            val adapter: BluetoothAdapter? = bm?.adapter
                            val am = getSystemService(Context.AUDIO_SERVICE) as? AudioManager
                            val list = mutableListOf<Map<String, Any>>()
                            val bonded: Set<BluetoothDevice> = adapter?.bondedDevices ?: emptySet()
                            for (dev in bonded) {
                                val name = dev.name ?: "Bluetooth Device"
                                val low = name.lowercase()
                                val cat = when {
                                    low.contains("watch") || low.contains("band") || low.contains("fit") -> "Smartwatch"
                                    low.contains("bud") || low.contains("pod") || low.contains("ear") || low.contains("head") || low.contains("tws") || low.contains("neck") -> "Earbuds / Audio"
                                    else -> "Bluetooth"
                                }
                                var isConnected = false
                                try {
                                    val m = dev.javaClass.getMethod("isConnected")
                                    isConnected = (m.invoke(dev) as? Boolean) ?: false
                                } catch (_: Exception) {}
                                list.add(
                                    mapOf(
                                        "name" to name,
                                        "address" to (dev.address ?: ""),
                                        "category" to cat,
                                        "connected" to isConnected
                                    )
                                )
                            }
                            result.success(
                                mapOf(
                                    "enabled" to (adapter?.isEnabled == true),
                                    "permissionRequired" to false,
                                    "scoOn" to (am?.isBluetoothScoOn == true),
                                    "devices" to list
                                )
                            )
                        } catch (e: Exception) {
                            result.success(
                                mapOf(
                                    "enabled" to false,
                                    "permissionRequired" to false,
                                    "scoOn" to false,
                                    "devices" to emptyList<Map<String, Any>>()
                                )
                            )
                        }
                    }
                    "setBluetoothSco" -> {
                        val enable = call.argument<Boolean>("enable") ?: true
                        try {
                            val am = getSystemService(Context.AUDIO_SERVICE) as? AudioManager
                            if (am != null) {
                                if (enable) {
                                    am.mode = AudioManager.MODE_IN_COMMUNICATION
                                    am.startBluetoothSco()
                                    am.isBluetoothScoOn = true
                                } else {
                                    am.isBluetoothScoOn = false
                                    am.stopBluetoothSco()
                                    am.mode = AudioManager.MODE_NORMAL
                                }
                            }
                            result.success(true)
                        } catch (_: Exception) {
                            result.success(false)
                        }
                    }
                    "openBluetoothSettings" -> {
                        try {
                            startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS))
                            result.success(true)
                        } catch (_: Exception) {
                            result.success(false)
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
                    else -> result.notImplemented()
                }
            }
    }
}
