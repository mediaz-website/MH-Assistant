package com.mediazzhub.mh_computer_assistant

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.mediazzhub.mh_computer_assistant.smartwatch.BleGenericAdapter
import com.mediazzhub.mh_computer_assistant.smartwatch.ManufacturerBridgeAdapter
import com.mediazzhub.mh_computer_assistant.smartwatch.SmartwatchAdapter
import com.mediazzhub.mh_computer_assistant.smartwatch.SmartwatchDevice
import com.mediazzhub.mh_computer_assistant.smartwatch.WatchCompanionBridge
import com.mediazzhub.mh_computer_assistant.smartwatch.WearOsAdapter
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private val btChannel = "com.mediazzhub.mh_assistant/bluetooth"
    private val watchChannel = "com.mediazzhub.mh_assistant/smartwatch"
    private val watchEventsChannel = "com.mediazzhub.mh_assistant/smartwatch_events"

    private val mainHandler = Handler(Looper.getMainLooper())
    private var watchEventSink: EventChannel.EventSink? = null
    private val discoveredDevices = linkedMapOf<String, SmartwatchDevice>()
    private val btRawDevices = linkedMapOf<String, BluetoothDevice>()

    private lateinit var wearOsAdapter: WearOsAdapter
    private lateinit var manufacturerAdapter: ManufacturerBridgeAdapter
    private lateinit var bleAdapter: BleGenericAdapter

    private fun hasBluetoothPerms(): Boolean {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED &&
                ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED
        } else {
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        }
    }

    private fun requestBluetoothAndNotifPerms() {
        val perms = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            perms.add(Manifest.permission.BLUETOOTH_CONNECT)
            perms.add(Manifest.permission.BLUETOOTH_SCAN)
        } else {
            perms.add(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            perms.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        ActivityCompat.requestPermissions(this, perms.toTypedArray(), 2001)
    }

    @SuppressLint("MissingPermission")
    private fun buildSmartwatchModel(
        dev: BluetoothDevice,
        rssi: Int? = null,
        battery: Int? = null,
        manufacturer: String? = null,
        modelName: String? = null,
        gattConnected: Boolean? = null,
    ): SmartwatchDevice {
        val addr = dev.address ?: ""
        btRawDevices[addr] = dev
        val adapters: List<SmartwatchAdapter> = listOf(wearOsAdapter, manufacturerAdapter, bleAdapter)
        val chosen = adapters.firstOrNull { it.supports(dev, this) } ?: bleAdapter

        var isConnected = gattConnected ?: false
        if (!isConnected) {
            try {
                val m = dev.javaClass.getMethod("isConnected")
                isConnected = (m.invoke(dev) as? Boolean) ?: false
            } catch (_: Exception) {}
        }

        val (brand, model) = manufacturerAdapter.inferBrandAndModel(dev, manufacturer, modelName)
        val caps = chosen.detectCapabilities(
            dev,
            this,
            hasBatteryService = battery != null,
            hasAudioProfile = dev.bluetoothClass?.majorDeviceClass == android.bluetooth.BluetoothClass.Device.Major.AUDIO_VIDEO,
        )
        return SmartwatchDevice(
            address = addr,
            name = (dev.name ?: model).ifBlank { "Smartwatch ($addr)" },
            brand = brand,
            model = model,
            connectionType = chosen.inferConnectionType(dev, this),
            isPaired = dev.bondState == BluetoothDevice.BOND_BONDED,
            isConnected = isConnected,
            batteryLevel = battery,
            rssi = rssi,
            capabilities = caps,
            adapterName = chosen.adapterName,
        )
    }

    private fun emitWatchEvent(payload: Map<String, Any?>) {
        mainHandler.post {
            watchEventSink?.success(payload)
        }
    }

    @SuppressLint("MissingPermission")
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        wearOsAdapter = WearOsAdapter()
        manufacturerAdapter = ManufacturerBridgeAdapter()
        bleAdapter = BleGenericAdapter(
            context = this,
            onDeviceDiscovered = { dev, rssi ->
                val addr = dev.address ?: return@BleGenericAdapter
                val existing = discoveredDevices[addr]
                val sw = buildSmartwatchModel(
                    dev,
                    rssi = rssi,
                    battery = existing?.batteryLevel,
                    manufacturer = existing?.brand,
                    modelName = existing?.model,
                    gattConnected = existing?.isConnected,
                )
                discoveredDevices[addr] = sw
                emitWatchEvent(mapOf("type" to "device_discovered", "device" to sw.toMap()))
            },
            onGattInfoUpdated = { addr, battery, mfg, mdl, connected ->
                val raw = btRawDevices[addr] ?: return@BleGenericAdapter
                val existing = discoveredDevices[addr]
                val sw = buildSmartwatchModel(
                    raw,
                    rssi = existing?.rssi,
                    battery = battery ?: existing?.batteryLevel,
                    manufacturer = mfg,
                    modelName = mdl,
                    gattConnected = connected,
                )
                discoveredDevices[addr] = sw
                emitWatchEvent(mapOf("type" to "device_updated", "device" to sw.toMap()))
            },
        )

        WatchCompanionBridge.eventSink = { ev -> emitWatchEvent(ev) }

        EventChannel(flutterEngine.dartExecutor.binaryMessenger, watchEventsChannel)
            .setStreamHandler(object : EventChannel.StreamHandler {
                override fun onListen(arguments: Any?, events: EventChannel.EventSink?) {
                    watchEventSink = events
                }

                override fun onCancel(arguments: Any?) {
                    watchEventSink = null
                }
            })

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, watchChannel)
            .setMethodCallHandler { call, result ->
                val bm = getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
                val adapter: BluetoothAdapter? = bm?.adapter
                when (call.method) {
                    "getPhoneInfo" -> {
                        result.success(
                            mapOf(
                                "manufacturer" to Build.MANUFACTURER,
                                "model" to Build.MODEL,
                                "androidVersion" to Build.VERSION.RELEASE,
                                "sdkInt" to Build.VERSION.SDK_INT,
                            )
                        )
                    }
                    "scanWatches" -> {
                        if (!hasBluetoothPerms()) {
                            requestBluetoothAndNotifPerms()
                            result.success(
                                mapOf(
                                    "permissionRequired" to true,
                                    "bluetoothEnabled" to (adapter?.isEnabled == true),
                                    "devices" to emptyList<Map<String, Any?>>(),
                                )
                            )
                            return@setMethodCallHandler
                        }
                        discoveredDevices.clear()
                        for (dev in (adapter?.bondedDevices ?: emptySet())) {
                            val sw = buildSmartwatchModel(dev)
                            discoveredDevices[sw.address] = sw
                        }
                        val scanning = bleAdapter.startScan(adapter, durationMs = 7000L)
                        result.success(
                            mapOf(
                                "permissionRequired" to false,
                                "bluetoothEnabled" to (adapter?.isEnabled == true),
                                "scanning" to scanning,
                                "devices" to discoveredDevices.values.map { it.toMap() },
                            )
                        )
                    }
                    "stopScan" -> {
                        bleAdapter.stopScan(adapter)
                        result.success(true)
                    }
                    "connectWatch" -> {
                        val addr = call.argument<String>("address") ?: ""
                        val dev = btRawDevices[addr] ?: adapter?.getRemoteDevice(addr)
                        if (dev == null) {
                            result.success(false)
                            return@setMethodCallHandler
                        }
                        if (dev.bondState != BluetoothDevice.BOND_BONDED) {
                            try {
                                dev.createBond()
                            } catch (_: Exception) {}
                        }
                        bleAdapter.connectAndInspectGatt(dev)
                        WatchCompanionBridge.postWatchControlNotification(
                            this,
                            dev.name ?: "Smartwatch",
                            isRecording = false,
                        )
                        result.success(true)
                    }
                    "disconnectWatch" -> {
                        bleAdapter.disconnectGatt()
                        result.success(true)
                    }
                    "postWatchControls" -> {
                        val watchName = call.argument<String>("watchName") ?: "Smartwatch"
                        val isRec = call.argument<Boolean>("isRecording") ?: false
                        WatchCompanionBridge.postWatchControlNotification(this, watchName, isRec)
                        result.success(true)
                    }
                    "postWatchReply" -> {
                        val title = call.argument<String>("title") ?: "MH Assistant"
                        val message = call.argument<String>("message") ?: ""
                        if (message.isNotBlank()) {
                            WatchCompanionBridge.postWatchAiReply(this, title, message)
                        }
                        result.success(true)
                    }
                    else -> result.notImplemented()
                }
            }

        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, btChannel)
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "getDevices" -> {
                        if (!hasBluetoothPerms()) {
                            requestBluetoothAndNotifPerms()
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
                        } catch (_: Exception) {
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
