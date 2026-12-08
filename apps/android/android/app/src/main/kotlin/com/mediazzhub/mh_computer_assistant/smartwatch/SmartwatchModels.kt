package com.mediazzhub.mh_computer_assistant.smartwatch

enum class WatchConnectionType(val key: String, val label: String) {
    WEAR_OS("wear_os", "Wear OS Data Layer"),
    BLE_GATT("ble_gatt", "Bluetooth LE (GATT)"),
    BLUETOOTH_CLASSIC("bt_classic", "Bluetooth Audio (HFP/A2DP)"),
    MEDIA_NOTIFICATION_BRIDGE("notification_bridge", "Notification & Media Bridge"),
}

data class SmartwatchCapabilities(
    val watchAppInstallSupported: Boolean = false,
    val remoteCommandSupported: Boolean = true,
    val microphoneInputSupported: Boolean = false,
    val speakerOutputSupported: Boolean = false,
    val mediaControlSupported: Boolean = true,
    val notificationActionsSupported: Boolean = true,
    val batteryStatusSupported: Boolean = false,
    val backgroundConnectionSupported: Boolean = true,
    val directNetworkSupported: Boolean = false,
) {
    fun toMap(): Map<String, Any> = mapOf(
        "watchAppInstallSupported" to watchAppInstallSupported,
        "remoteCommandSupported" to remoteCommandSupported,
        "microphoneInputSupported" to microphoneInputSupported,
        "speakerOutputSupported" to speakerOutputSupported,
        "mediaControlSupported" to mediaControlSupported,
        "notificationActionsSupported" to notificationActionsSupported,
        "batteryStatusSupported" to batteryStatusSupported,
        "backgroundConnectionSupported" to backgroundConnectionSupported,
        "directNetworkSupported" to directNetworkSupported,
    )
}

data class SmartwatchDevice(
    val address: String,
    val name: String,
    val brand: String,
    val model: String,
    val connectionType: WatchConnectionType,
    val isPaired: Boolean,
    val isConnected: Boolean,
    val batteryLevel: Int? = null,
    val rssi: Int? = null,
    val capabilities: SmartwatchCapabilities,
    val adapterName: String,
) {
    val compatibilityStatus: String
        get() = when {
            capabilities.watchAppInstallSupported && capabilities.microphoneInputSupported -> "Full (Wear OS + Mic)"
            capabilities.microphoneInputSupported || capabilities.batteryStatusSupported -> "Supported (BLE / Audio)"
            else -> "Phone-Mediated (Notifications & Media)"
        }

    val supportedControls: List<String>
        get() = buildList {
            add("Start Voice Chat")
            add("Stop / Interrupt AI")
            add("Emergency Stop")
            if (capabilities.microphoneInputSupported) add("Watch Mic Input")
            if (capabilities.speakerOutputSupported) add("Watch Speaker Output")
            if (capabilities.notificationActionsSupported) add("Task & AI Notifications")
            if (capabilities.mediaControlSupported) add("Media Button Trigger")
            if (capabilities.watchAppInstallSupported) add("Wear OS Companion App")
        }

    fun toMap(): Map<String, Any?> = mapOf(
        "address" to address,
        "name" to name,
        "brand" to brand,
        "model" to model,
        "connectionType" to connectionType.key,
        "connectionLabel" to connectionType.label,
        "isPaired" to isPaired,
        "isConnected" to isConnected,
        "batteryLevel" to batteryLevel,
        "rssi" to rssi,
        "capabilities" to capabilities.toMap(),
        "adapterName" to adapterName,
        "compatibilityStatus" to compatibilityStatus,
        "supportedControls" to supportedControls,
    )
}
