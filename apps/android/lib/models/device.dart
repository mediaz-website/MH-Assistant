import 'dart:convert';

enum QualityPreset {
  auto('Auto', 1280, 720, 20),
  hd720('720p', 1280, 720, 25),
  fhd1080('1080p', 1920, 1080, 30),
  low480('480p Saver', 854, 480, 10);

  final String label;
  final int width;
  final int height;
  final int fps;

  const QualityPreset(this.label, this.width, this.height, this.fps);
}

class PairedDevice {
  final String hostId;
  final String hostName;
  final String relayUrl;
  final String deviceId;
  final String token;
  final DateTime pairedAt;
  final bool online;
  final String macAddress;
  final String wolCapability;
  final DateTime? lastSeen;
  final String triggerType; // 'wol' | 'switchbot' | 'webhook'
  final String switchbotToken;
  final String switchbotSecret;
  final String switchbotDeviceId;
  final String webhookUrl;
  final String webhookBearerToken;
  final String acWebhookUrl;

  const PairedDevice({
    required this.hostId,
    required this.hostName,
    required this.relayUrl,
    required this.deviceId,
    required this.token,
    required this.pairedAt,
    this.online = false,
    this.macAddress = '',
    this.wolCapability = 'sleep_only',
    this.lastSeen,
    this.triggerType = 'wol',
    this.switchbotToken = '',
    this.switchbotSecret = '',
    this.switchbotDeviceId = '',
    this.webhookUrl = '',
    this.webhookBearerToken = '',
    this.acWebhookUrl = '',
  });

  PairedDevice copyWith({
    String? hostName,
    String? relayUrl,
    bool? online,
    String? macAddress,
    String? wolCapability,
    DateTime? lastSeen,
    String? triggerType,
    String? switchbotToken,
    String? switchbotSecret,
    String? switchbotDeviceId,
    String? webhookUrl,
    String? webhookBearerToken,
    String? acWebhookUrl,
  }) {
    return PairedDevice(
      hostId: hostId,
      hostName: hostName ?? this.hostName,
      relayUrl: relayUrl ?? this.relayUrl,
      deviceId: deviceId,
      token: token,
      pairedAt: pairedAt,
      online: online ?? this.online,
      macAddress: macAddress ?? this.macAddress,
      wolCapability: wolCapability ?? this.wolCapability,
      lastSeen: lastSeen ?? this.lastSeen,
      triggerType: triggerType ?? this.triggerType,
      switchbotToken: switchbotToken ?? this.switchbotToken,
      switchbotSecret: switchbotSecret ?? this.switchbotSecret,
      switchbotDeviceId: switchbotDeviceId ?? this.switchbotDeviceId,
      webhookUrl: webhookUrl ?? this.webhookUrl,
      webhookBearerToken: webhookBearerToken ?? this.webhookBearerToken,
      acWebhookUrl: acWebhookUrl ?? this.acWebhookUrl,
    );
  }

  Map<String, dynamic> toJson() => {
        'host_id': hostId,
        'host_name': hostName,
        'relay_url': relayUrl,
        'device_id': deviceId,
        'token': token,
        'paired_at': pairedAt.toIso8601String(),
        'mac_address': macAddress,
        'wol_capability': wolCapability,
        if (lastSeen != null) 'last_seen': lastSeen!.toIso8601String(),
        'trigger_type': triggerType,
        'switchbot_token': switchbotToken,
        'switchbot_secret': switchbotSecret,
        'switchbot_device_id': switchbotDeviceId,
        'webhook_url': webhookUrl,
        'webhook_bearer_token': webhookBearerToken,
        'ac_webhook_url': acWebhookUrl,
      };

  factory PairedDevice.fromJson(Map<String, dynamic> json) {
    return PairedDevice(
      hostId: json['host_id'] as String,
      hostName: json['host_name'] as String,
      relayUrl: json['relay_url'] as String,
      deviceId: json['device_id'] as String,
      token: json['token'] as String,
      pairedAt: DateTime.parse(json['paired_at'] as String),
      macAddress: (json['mac_address'] as String?) ?? '',
      wolCapability: (json['wol_capability'] as String?) ?? 'sleep_only',
      lastSeen: json['last_seen'] != null
          ? DateTime.tryParse(json['last_seen'] as String)
          : null,
      triggerType: (json['trigger_type'] as String?) ?? 'wol',
      switchbotToken: (json['switchbot_token'] as String?) ?? '',
      switchbotSecret: (json['switchbot_secret'] as String?) ?? '',
      switchbotDeviceId: (json['switchbot_device_id'] as String?) ?? '',
      webhookUrl: (json['webhook_url'] as String?) ?? '',
      webhookBearerToken: (json['webhook_bearer_token'] as String?) ?? '',
      acWebhookUrl: (json['ac_webhook_url'] as String?) ?? '',
    );
  }
}

/// Mirrors `mh_protocol.pairing.PairingCodePayload` from the Windows agent.
class PairingPayload {
  final String hostId;
  final String hostName;
  final String pairingCode;
  final String relayUrl;
  final DateTime expiresAt;

  const PairingPayload({
    required this.hostId,
    required this.hostName,
    required this.pairingCode,
    required this.relayUrl,
    required this.expiresAt,
  });

  static PairingPayload? tryParseQrJson(String raw) {
    final trimmed = raw.trim();
    if (trimmed.startsWith('mhpair://')) {
      return tryParsePairLink(trimmed);
    }
    try {
      final map = jsonDecode(trimmed) as Map<String, dynamic>;
      final hostId = (map['host_id'] as String?) ?? '';
      final code = ((map['pairing_code'] ?? map['code']) as String?) ?? '';
      if (hostId.isEmpty || code.isEmpty) {
        return null;
      }
      return PairingPayload(
        hostId: hostId,
        hostName: (map['host_name'] as String?) ?? 'Windows PC',
        pairingCode: code,
        relayUrl: (map['relay_url'] as String?) ?? 'ws://10.0.2.2:8765',
        expiresAt: map['expires_at'] != null
            ? DateTime.parse(map['expires_at'] as String)
            : DateTime.now().add(const Duration(minutes: 5)),
      );
    } catch (_) {
      return null;
    }
  }

  static PairingPayload? tryParsePairLink(String raw) {
    try {
      final uri = Uri.parse(raw.trim());
      if (uri.scheme != 'mhpair') return null;
      final q = uri.queryParameters;
      final hostId = q['host_id'];
      final code = q['code'] ?? q['pairing_code'];
      if (hostId == null || hostId.isEmpty || code == null || code.isEmpty) {
        return null;
      }
      return PairingPayload(
        hostId: hostId,
        hostName: q['host_name']?.isNotEmpty == true ? q['host_name']! : 'Windows PC',
        pairingCode: code,
        relayUrl: q['relay_url']?.isNotEmpty == true ? q['relay_url']! : 'ws://10.0.2.2:8765',
        expiresAt: DateTime.now().add(const Duration(hours: 1)),
      );
    } catch (_) {
      return null;
    }
  }
}

/// Mirrors `mh_protocol.remote.InputEvent` on the Windows agent.
class RemoteInputEvent {
  final String eventType;
  final double? x;
  final double? y;
  final String button;
  final int deltaY;
  final String? key;
  final String? text;
  final double? zoomScale;
  final bool? enabled;

  const RemoteInputEvent({
    required this.eventType,
    this.x,
    this.y,
    this.button = 'left',
    this.deltaY = 0,
    this.key,
    this.text,
    this.zoomScale,
    this.enabled,
  });

  Map<String, dynamic> toJson() => {
        'event_type': eventType,
        if (x != null) 'x': x,
        if (y != null) 'y': y,
        'button': button,
        'delta_y': deltaY,
        if (key != null) 'key': key,
        if (text != null) 'text': text,
        if (zoomScale != null) 'zoom_scale': zoomScale,
        if (enabled != null) 'enabled': enabled,
      };
}
