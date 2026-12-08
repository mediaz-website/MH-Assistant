package com.mediazzhub.mh_computer_assistant.smartwatch

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Handler
import android.os.Looper
import java.util.UUID

/**
 * Standard Bluetooth Low Energy (BLE) + GATT adapter.
 * Reads standard Battery Service (0x180F / 0x2A19) and Device Info (0x180A)
 * without relying on proprietary or undocumented vendor protocols.
 */
class BleGenericAdapter(
    private val context: Context,
    private val onDeviceDiscovered: (BluetoothDevice, Int) -> Unit,
    private val onGattInfoUpdated: (address: String, battery: Int?, manufacturer: String?, model: String?, connected: Boolean) -> Unit,
) : SmartwatchAdapter {

    companion object {
        val BATTERY_SERVICE_UUID: UUID = UUID.fromString("0000180F-0000-1000-8000-00805F9B34FB")
        val BATTERY_LEVEL_UUID: UUID = UUID.fromString("00002A19-0000-1000-8000-00805F9B34FB")
        val DEVICE_INFO_SERVICE_UUID: UUID = UUID.fromString("0000180A-0000-1000-8000-00805F9B34FB")
        val MANUFACTURER_NAME_UUID: UUID = UUID.fromString("00002A29-0000-1000-8000-00805F9B34FB")
        val MODEL_NUMBER_UUID: UUID = UUID.fromString("00002A24-0000-1000-8000-00805F9B34FB")
    }

    override val adapterName: String = "BleGenericAdapter"

    private var activeGatt: BluetoothGatt? = null
    private var scanCallback: ScanCallback? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    override fun supports(device: BluetoothDevice, context: Context): Boolean =
        device.type == BluetoothDevice.DEVICE_TYPE_LE || device.type == BluetoothDevice.DEVICE_TYPE_DUAL

    override fun inferConnectionType(device: BluetoothDevice, context: Context): WatchConnectionType =
        WatchConnectionType.BLE_GATT

    override fun detectCapabilities(
        device: BluetoothDevice,
        context: Context,
        hasBatteryService: Boolean,
        hasAudioProfile: Boolean,
    ): SmartwatchCapabilities = SmartwatchCapabilities(
        watchAppInstallSupported = false,
        remoteCommandSupported = true,
        microphoneInputSupported = hasAudioProfile,
        speakerOutputSupported = hasAudioProfile,
        mediaControlSupported = true,
        notificationActionsSupported = true,
        batteryStatusSupported = hasBatteryService,
        backgroundConnectionSupported = true,
        directNetworkSupported = false,
    )

    @SuppressLint("MissingPermission")
    fun startScan(adapter: BluetoothAdapter?, durationMs: Long = 8000L): Boolean {
        val scanner = adapter?.bluetoothLeScanner ?: return false
        stopScan(adapter)
        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                val dev = result.device ?: return
                onDeviceDiscovered(dev, result.rssi)
            }
        }
        scanCallback = cb
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        scanner.startScan(null, settings, cb)
        mainHandler.postDelayed({ stopScan(adapter) }, durationMs)
        return true
    }

    @SuppressLint("MissingPermission")
    fun stopScan(adapter: BluetoothAdapter?) {
        val cb = scanCallback ?: return
        try {
            adapter?.bluetoothLeScanner?.stopScan(cb)
        } catch (_: Exception) {}
        scanCallback = null
    }

    @SuppressLint("MissingPermission")
    fun connectAndInspectGatt(device: BluetoothDevice) {
        disconnectGatt()
        var battery: Int? = null
        var manufacturer: String? = null
        var model: String? = null

        val pendingReads = mutableListOf<BluetoothGattCharacteristic>()

        fun readNext(gatt: BluetoothGatt) {
            if (pendingReads.isEmpty()) {
                onGattInfoUpdated(device.address ?: "", battery, manufacturer, model, true)
                return
            }
            val ch = pendingReads.removeAt(0)
            gatt.readCharacteristic(ch)
        }

        activeGatt = device.connectGatt(context, false, object : BluetoothGattCallback() {
            override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    onGattInfoUpdated(device.address ?: "", battery, manufacturer, model, true)
                    gatt.discoverServices()
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    onGattInfoUpdated(device.address ?: "", battery, manufacturer, model, false)
                }
            }

            override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
                if (status != BluetoothGatt.GATT_SUCCESS) return
                gatt.getService(BATTERY_SERVICE_UUID)?.getCharacteristic(BATTERY_LEVEL_UUID)?.let {
                    pendingReads.add(it)
                }
                gatt.getService(DEVICE_INFO_SERVICE_UUID)?.let { info ->
                    info.getCharacteristic(MANUFACTURER_NAME_UUID)?.let { pendingReads.add(it) }
                    info.getCharacteristic(MODEL_NUMBER_UUID)?.let { pendingReads.add(it) }
                }
                readNext(gatt)
            }

            @Deprecated("Deprecated in API 33")
            override fun onCharacteristicRead(
                gatt: BluetoothGatt,
                characteristic: BluetoothGattCharacteristic,
                status: Int,
            ) {
                if (status == BluetoothGatt.GATT_SUCCESS) {
                    val bytes = characteristic.value
                    when (characteristic.uuid) {
                        BATTERY_LEVEL_UUID -> if (bytes != null && bytes.isNotEmpty()) {
                            battery = bytes[0].toInt() and 0xFF
                        }
                        MANUFACTURER_NAME_UUID -> if (bytes != null) {
                            manufacturer = String(bytes, Charsets.UTF_8).trim()
                        }
                        MODEL_NUMBER_UUID -> if (bytes != null) {
                            model = String(bytes, Charsets.UTF_8).trim()
                        }
                    }
                }
                readNext(gatt)
            }
        })
    }

    @SuppressLint("MissingPermission")
    fun disconnectGatt() {
        try {
            activeGatt?.disconnect()
            activeGatt?.close()
        } catch (_: Exception) {}
        activeGatt = null
    }
}
