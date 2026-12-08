package com.mediazzhub.mh_computer_assistant.smartwatch

import android.bluetooth.BluetoothDevice
import android.content.Context

interface SmartwatchAdapter {
    val adapterName: String
    fun supports(device: BluetoothDevice, context: Context): Boolean
    fun detectCapabilities(
        device: BluetoothDevice,
        context: Context,
        hasBatteryService: Boolean = false,
        hasAudioProfile: Boolean = false,
    ): SmartwatchCapabilities
    fun inferConnectionType(device: BluetoothDevice, context: Context): WatchConnectionType
}
