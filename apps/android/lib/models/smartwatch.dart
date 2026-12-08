class SmartwatchCapabilities {
  final bool watchAppInstallSupported;
  final bool remoteCommandSupported;
  final bool microphoneInputSupported;
  final bool speakerOutputSupported;
  final bool mediaControlSupported;
  final bool notificationActionsSupported;
  final bool batteryStatusSupported;
  final bool backgroundConnectionSupported;
  final bool directNetworkSupported;

  const SmartwatchCapabilities({
    this.watchAppInstallSupported = false,
    this.remoteCommandSupported = true,
    this.microphoneInputSupported = false,
    this.speakerOutputSupported = false,
    this.mediaControlSupported = true,
    this.notificationActionsSupported = true,
    this.batteryStatusSupported = false,
    this.backgroundConnectionSupported = true,
    this.directNetworkSupported = false,
  });

  factory SmartwatchCapabilities.fromMap(Map<dynamic, dynamic>? raw) {
    final m = raw ?? const {};
    return SmartwatchCapabilities(
      watchAppInstallSupported: m['watchAppInstallSupported'] == true,
      remoteCommandSupported: m['remoteCommandSupported'] != false,
      microphoneInputSupported: m['microphoneInputSupported'] == true,
      speakerOutputSupported: m['speakerOutputSupported'] == true,
      mediaControlSupported: m['mediaControlSupported'] != false,
      notificationActionsSupported: m['notificationActionsSupported'] != false,
      batteryStatusSupported: m['batteryStatusSupported'] == true,
      backgroundConnectionSupported: m['backgroundConnectionSupported'] != false,
      directNetworkSupported: m['directNetworkSupported'] == true,
    );
  }
}

class SmartwatchDevice {
  final String address;
  final String name;
  final String brand;
  final String model;
  final String connectionType;
  final String connectionLabel;
  final bool isPaired;
  final bool isConnected;
  final int? batteryLevel;
  final int? rssi;
  final SmartwatchCapabilities capabilities;
  final String adapterName;
  final String compatibilityStatus;
  final List<String> supportedControls;

  const SmartwatchDevice({
    required this.address,
    required this.name,
    required this.brand,
    required this.model,
    required this.connectionType,
    required this.connectionLabel,
    required this.isPaired,
    required this.isConnected,
    this.batteryLevel,
    this.rssi,
    required this.capabilities,
    required this.adapterName,
    required this.compatibilityStatus,
    required this.supportedControls,
  });

  factory SmartwatchDevice.fromMap(Map<dynamic, dynamic> raw) {
    final caps = SmartwatchCapabilities.fromMap(raw['capabilities'] as Map?);
    final controls = (raw['supportedControls'] as List<dynamic>? ?? [])
        .map((e) => e.toString())
        .toList();
    return SmartwatchDevice(
      address: (raw['address'] ?? '').toString(),
      name: (raw['name'] ?? 'Smartwatch').toString(),
      brand: (raw['brand'] ?? 'Compatible').toString(),
      model: (raw['model'] ?? 'Watch').toString(),
      connectionType: (raw['connectionType'] ?? 'notification_bridge').toString(),
      connectionLabel: (raw['connectionLabel'] ?? 'Notification & Media Bridge').toString(),
      isPaired: raw['isPaired'] == true,
      isConnected: raw['isConnected'] == true,
      batteryLevel: raw['batteryLevel'] is int ? raw['batteryLevel'] as int : null,
      rssi: raw['rssi'] is int ? raw['rssi'] as int : null,
      capabilities: caps,
      adapterName: (raw['adapterName'] ?? 'ManufacturerBridgeAdapter').toString(),
      compatibilityStatus: (raw['compatibilityStatus'] ?? 'Phone-Mediated').toString(),
      supportedControls: controls,
    );
  }
}
