package com.mediazzhub.mh_computer_assistant.smartwatch

import android.annotation.SuppressLint
import android.bluetooth.BluetoothClass
import android.bluetooth.BluetoothDevice
import android.content.Context

/**
 * Phone-mediated compatibility adapter for closed & third-party smartwatch ecosystems
 * (Noise, Fire-Boltt, boAt, Amazfit, Redmi/Xiaomi, Realme, Samsung, OnePlus, etc.)
 * using documented Android Notification Actions, Media Controls, and Bluetooth HFP/Audio.
 */
class ManufacturerBridgeAdapter : SmartwatchAdapter {
    override val adapterName: String = "ManufacturerBridgeAdapter"

    @SuppressLint("MissingPermission")
    override fun supports(device: BluetoothDevice, context: Context): Boolean {
        val major = device.bluetoothClass?.majorDeviceClass
        val name = (device.name ?: "").lowercase()
        return major == BluetoothClass.Device.Major.WEARABLE ||
            major == BluetoothClass.Device.Major.AUDIO_VIDEO ||
            name.contains("watch") ||
            name.contains("band") ||
            name.contains("fit") ||
            name.contains("amazfit") ||
            name.contains("noise") ||
            name.contains("boltt") ||
            name.contains("boat") ||
            name.contains("realme") ||
            name.contains("redmi") ||
            name.contains("xiaomi") ||
            name.contains("galaxy") ||
            name.contains("oneplus") ||
            name.contains("bud") ||
            name.contains("pod")
    }

    @SuppressLint("MissingPermission")
    override fun inferConnectionType(device: BluetoothDevice, context: Context): WatchConnectionType {
        val major = device.bluetoothClass?.majorDeviceClass
        return if (major == BluetoothClass.Device.Major.AUDIO_VIDEO) {
            WatchConnectionType.BLUETOOTH_CLASSIC
        } else {
            WatchConnectionType.MEDIA_NOTIFICATION_BRIDGE
        }
    }

    @SuppressLint("MissingPermission")
    override fun detectCapabilities(
        device: BluetoothDevice,
        context: Context,
        hasBatteryService: Boolean,
        hasAudioProfile: Boolean,
    ): SmartwatchCapabilities {
        val major = device.bluetoothClass?.majorDeviceClass
        val audioCapable = hasAudioProfile || major == BluetoothClass.Device.Major.AUDIO_VIDEO
        return SmartwatchCapabilities(
            watchAppInstallSupported = false,
            remoteCommandSupported = true,
            microphoneInputSupported = audioCapable,
            speakerOutputSupported = audioCapable,
            mediaControlSupported = true,
            notificationActionsSupported = true,
            batteryStatusSupported = hasBatteryService,
            backgroundConnectionSupported = true,
            directNetworkSupported = false,
        )
    }

    @SuppressLint("MissingPermission")
    fun inferBrandAndModel(device: BluetoothDevice, gattManufacturer: String?, gattModel: String?): Pair<String, String> {
        val rawName = (device.name ?: "Smartwatch").trim()
        if (!gattManufacturer.isNullOrBlank()) {
            return gattManufacturer to (gattModel ?: rawName)
        }
        val low = rawName.lowercase()
        val brand = when {
            low.contains("samsung") || low.contains("galaxy") -> "Samsung"
            low.contains("pixel") || low.contains("google") -> "Google"
            low.contains("oneplus") -> "OnePlus"
            low.contains("noise") || low.contains("colorfit") -> "Noise"
            low.contains("fire-boltt") || low.contains("boltt") -> "Fire-Boltt"
            low.contains("boat") || low.contains("wave") -> "boAt"
            low.contains("amazfit") || low.contains("zepp") -> "Amazfit"
            low.contains("redmi") -> "Redmi"
            low.contains("xiaomi") || low.contains("mi ") -> "Xiaomi"
            low.contains("realme") -> "Realme"
            else -> "Generic / Compatible"
        }
        return brand to (gattModel ?: rawName)
    }
}
