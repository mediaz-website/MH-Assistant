package com.mediazzhub.mh_computer_assistant.smartwatch

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.content.Context
import android.content.pm.PackageManager

/**
 * Wear OS Adapter for Google Pixel Watch, Samsung Galaxy Watch (Wear OS),
 * OnePlus Watch (Wear OS), Xiaomi Watch (Wear OS), and compatible Wear OS devices.
 */
class WearOsAdapter : SmartwatchAdapter {
    override val adapterName: String = "WearOsAdapter"

    private val wearCompanionPackages = listOf(
        "com.google.android.wearable.app",
        "com.samsung.android.app.watchmanager",
        "com.heytap.wearable.health",
        "com.oneplus.wearable",
    )

    private fun isWearCompanionInstalled(context: Context): Boolean {
        val pm = context.packageManager
        return wearCompanionPackages.any { pkg ->
            try {
                pm.getPackageInfo(pkg, 0)
                true
            } catch (_: PackageManager.NameNotFoundException) {
                false
            }
        }
    }

    @SuppressLint("MissingPermission")
    override fun supports(device: BluetoothDevice, context: Context): Boolean {
        val name = (device.name ?: "").lowercase()
        val looksLikeWearOs = name.contains("pixel watch") ||
            name.contains("galaxy watch") ||
            name.contains("oneplus watch") ||
            name.contains("wear os") ||
            name.contains("ticwatch")
        return looksLikeWearOs && isWearCompanionInstalled(context)
    }

    override fun inferConnectionType(device: BluetoothDevice, context: Context): WatchConnectionType =
        WatchConnectionType.WEAR_OS

    override fun detectCapabilities(
        device: BluetoothDevice,
        context: Context,
        hasBatteryService: Boolean,
        hasAudioProfile: Boolean,
    ): SmartwatchCapabilities = SmartwatchCapabilities(
        watchAppInstallSupported = true,
        remoteCommandSupported = true,
        microphoneInputSupported = true,
        speakerOutputSupported = true,
        mediaControlSupported = true,
        notificationActionsSupported = true,
        batteryStatusSupported = true,
        backgroundConnectionSupported = true,
        directNetworkSupported = true,
    )
}
