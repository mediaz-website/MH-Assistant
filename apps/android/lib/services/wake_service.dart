import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import '../models/device.dart';

class WakeProgress {
  final String status;
  final String message;
  final bool isError;
  final bool isDone;

  const WakeProgress({
    required this.status,
    required this.message,
    this.isError = false,
    this.isDone = false,
  });
}

class WakeService {
  static Uri _httpBaseFromRelay(String relayUrl) {
    final uri = Uri.parse(relayUrl);
    final scheme = uri.scheme == 'wss' ? 'https' : 'http';
    return Uri(
      scheme: scheme,
      host: uri.host,
      port: uri.hasPort ? uri.port : null,
    );
  }

  /// Build SwitchBot Open API v1.1 HMAC-SHA256 signed headers.
  static Map<String, String> buildSwitchBotHeaders({
    required String token,
    required String secret,
    String? timestampMs,
    String? nonce,
  }) {
    final t = timestampMs ?? DateTime.now().millisecondsSinceEpoch.toString();
    final n = nonce ?? 'mh-$t';
    final data = utf8.encode('$token$t$n');
    final hmac = Hmac(sha256, utf8.encode(secret));
    final sign = base64Encode(hmac.convert(data).bytes).toUpperCase();
    return {
      'Authorization': token,
      'sign': sign,
      't': t,
      'nonce': n,
      'Content-Type': 'application/json; charset=utf8',
    };
  }

  static Future<Map<String, dynamic>?> fetchPowerProfile(
    PairedDevice device,
  ) async {
    try {
      final base = _httpBaseFromRelay(device.relayUrl);
      final resp = await http
          .get(base.replace(path: '/api/power-profile'))
          .timeout(const Duration(seconds: 4));
      if (resp.statusCode == 200) {
        return jsonDecode(resp.body) as Map<String, dynamic>;
      }
    } catch (_) {}
    return null;
  }

  static Stream<WakeProgress> powerOnFingerbot(PairedDevice device) async* {
    if (device.webhookUrl.trim().isNotEmpty &&
        device.switchbotToken.trim().isEmpty) {
      yield* _triggerWebhook(device, device.webhookUrl, label: 'Fingerbot');
      return;
    }
    yield* _triggerSwitchBot(device);
  }

  static Stream<WakeProgress> powerOnAcWol(PairedDevice device) async* {
    if (device.acWebhookUrl.trim().isNotEmpty) {
      yield* _triggerWebhook(device, device.acWebhookUrl, label: 'AC Smart Plug');
      return;
    }
    yield* _triggerWol(device);
  }

  static Stream<WakeProgress> powerOnDevice(PairedDevice device) async* {
    if (device.triggerType == 'switchbot') {
      yield* _triggerSwitchBot(device);
      return;
    }
    if (device.triggerType == 'webhook') {
      yield* _triggerWebhook(device, device.webhookUrl, label: 'Fingerbot');
      return;
    }
    yield* _triggerWol(device);
  }

  static Uint8List? _buildMagicPacket(String mac) {
    final clean = mac.replaceAll(RegExp(r'[^0-9A-Fa-f]'), '');
    if (clean.length != 12) return null;
    final macBytes = List<int>.generate(
      6,
      (i) => int.parse(clean.substring(i * 2, i * 2 + 2), radix: 16),
    );
    final packet = Uint8List(102);
    for (var i = 0; i < 6; i++) {
      packet[i] = 0xFF;
    }
    for (var i = 0; i < 16; i++) {
      packet.setRange(6 + i * 6, 12 + i * 6, macBytes);
    }
    return packet;
  }

  static Future<int> _sendLocalWolPacket(Uint8List packet) async {
    var sentCount = 0;
    final targets = <InternetAddress>{InternetAddress('255.255.255.255')};
    try {
      final ifaces = await NetworkInterface.list(
        type: InternetAddressType.IPv4,
      );
      for (final iface in ifaces) {
        for (final addr in iface.addresses) {
          final parts = addr.address.split('.');
          if (parts.length == 4 && !addr.isLoopback) {
            targets.add(
              InternetAddress('${parts[0]}.${parts[1]}.${parts[2]}.255'),
            );
          }
        }
      }
    } catch (_) {}

    final socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    try {
      socket.broadcastEnabled = true;
      for (final target in targets) {
        for (final port in const [9, 7]) {
          final n = socket.send(packet, target, port);
          if (n > 0) sentCount++;
        }
      }
    } finally {
      socket.close();
    }
    return sentCount;
  }

  static Stream<WakeProgress> _triggerWol(PairedDevice device) async* {
    if (device.macAddress.trim().isEmpty) {
      yield const WakeProgress(
        status: 'not_supported',
        message:
            'MAC address missing. Tap ⚡ Power ON Setup on card to set PC MAC address (or configure Fingerbot).',
        isError: true,
        isDone: true,
      );
      return;
    }

    final packet = _buildMagicPacket(device.macAddress);
    if (packet == null) {
      yield WakeProgress(
        status: 'failed',
        message: 'Invalid MAC address format: ${device.macAddress}',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield const WakeProgress(
      status: 'sending_magic_packet',
      message: 'Sending Wake-on-LAN Magic Packet over Wi-Fi...',
    );

    try {
      final count = await _sendLocalWolPacket(packet);
      if (count > 0) {
        yield WakeProgress(
          status: 'waiting_for_host',
          message:
              'Magic Packet sent to ${device.macAddress} ($count broadcasts). Wait 10-20s for PC to boot, then tap Connect.',
          isDone: true,
        );
        return;
      }
    } catch (e) {
      yield WakeProgress(
        status: 'failed',
        message: 'Local Wi-Fi WoL failed: $e',
        isError: true,
        isDone: true,
      );
      return;
    }

    final base = _httpBaseFromRelay(device.relayUrl);
    http.Response resp;
    try {
      resp = await http
          .post(
            base.replace(path: '/devices/${device.deviceId}/wake'),
            headers: {
              'Content-Type': 'application/json',
              'X-MH-Device-Id': device.deviceId,
              'Authorization': 'Bearer ${device.token}',
            },
            body: jsonEncode({
              'mac_address': device.macAddress,
              'broadcast_ip': '255.255.255.255',
              'wol_port': 9,
            }),
          )
          .timeout(const Duration(seconds: 6));
    } catch (_) {
      yield const WakeProgress(
        status: 'failed',
        message: 'Network gateway offline or device not reachable.',
        isError: true,
        isDone: true,
      );
      return;
    }

    if (resp.statusCode == 401 || resp.statusCode == 403) {
      yield const WakeProgress(
        status: 'failed',
        message: 'Unauthorized wake request. Please re-pair this device.',
        isError: true,
        isDone: true,
      );
      return;
    }

    if (resp.statusCode >= 400) {
      yield WakeProgress(
        status: 'failed',
        message: 'Wake request failed (${resp.statusCode}).',
        isError: true,
        isDone: true,
      );
      return;
    }

    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    final requestId = data['request_id'] as String?;
    final initialStatus = (data['status'] as String?) ?? 'waiting_for_host';
    if (initialStatus == 'not_supported') {
      yield WakeProgress(
        status: 'not_supported',
        message: (data['detail'] as String?) ?? 'WoL not supported.',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield const WakeProgress(
      status: 'waiting_for_host',
      message: 'Waiting for laptop...',
    );

    if (requestId == null) {
      yield const WakeProgress(
        status: 'failed',
        message: 'Timed out waiting for wake confirmation.',
        isError: true,
        isDone: true,
      );
      return;
    }

    for (var i = 0; i < 6; i++) {
      await Future<void>.delayed(const Duration(seconds: 2));
      try {
        final poll = await http
            .get(
              base.replace(path: '/wake-requests/$requestId'),
              headers: {
                'X-MH-Device-Id': device.deviceId,
                'Authorization': 'Bearer ${device.token}',
              },
            )
            .timeout(const Duration(seconds: 3));
        if (poll.statusCode == 200) {
          final pData = jsonDecode(poll.body) as Map<String, dynamic>;
          final st = (pData['status'] as String?) ?? 'waiting_for_host';
          if (st == 'connected') {
            yield const WakeProgress(
              status: 'connected',
              message: 'Laptop online — Connected!',
              isDone: true,
            );
            return;
          }
          if (st == 'host_booting') {
            yield const WakeProgress(
              status: 'host_booting',
              message: 'Laptop booting...',
            );
          }
          if (st == 'failed') {
            yield WakeProgress(
              status: 'failed',
              message: (pData['detail'] as String?) ?? 'Wake failed.',
              isError: true,
              isDone: true,
            );
            return;
          }
        }
      } catch (_) {}
    }

    yield const WakeProgress(
      status: 'waiting_for_host',
      message: 'Magic packet sent. Tap Connect once laptop finishes booting.',
      isDone: true,
    );
  }

  static Stream<WakeProgress> _triggerSwitchBot(PairedDevice device) async* {
    if (device.switchbotToken.isEmpty ||
        device.switchbotSecret.isEmpty ||
        device.switchbotDeviceId.isEmpty) {
      yield const WakeProgress(
        status: 'failed',
        message:
            'SwitchBot Token, Secret & Device ID missing. Tap Power Setup on card.',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield const WakeProgress(
      status: 'sending_magic_packet',
      message: 'Pressing laptop power button via SwitchBot Fingerbot...',
    );

    try {
      final headers = buildSwitchBotHeaders(
        token: device.switchbotToken.trim(),
        secret: device.switchbotSecret.trim(),
      );
      final resp = await http
          .post(
            Uri.parse(
              'https://api.switch-bot.com/v1.1/devices/${device.switchbotDeviceId.trim()}/commands',
            ),
            headers: headers,
            body: jsonEncode({
              'command': 'press',
              'parameter': 'default',
              'commandType': 'command',
            }),
          )
          .timeout(const Duration(seconds: 8));
      if (resp.statusCode != 200) {
        yield WakeProgress(
          status: 'failed',
          message: 'SwitchBot API error (${resp.statusCode}). Check credentials.',
          isError: true,
          isDone: true,
        );
        return;
      }
      final body = jsonDecode(resp.body) as Map<String, dynamic>;
      if ((body['statusCode'] as num?)?.toInt() != 100) {
        yield WakeProgress(
          status: 'failed',
          message: 'SwitchBot error: ${body['message'] ?? body['statusCode']}',
          isError: true,
          isDone: true,
        );
        return;
      }
    } catch (e) {
      yield WakeProgress(
        status: 'failed',
        message: 'SwitchBot request failed: $e',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield const WakeProgress(
      status: 'host_booting',
      message: 'Fingerbot pressed power button! Laptop booting — tap Connect in ~20s.',
      isDone: true,
    );
  }

  static Stream<WakeProgress> _triggerWebhook(
    PairedDevice device,
    String targetUrl, {
    String label = 'Fingerbot',
  }) async* {
    final rawUrl = targetUrl.trim();
    final uri = Uri.tryParse(rawUrl);
    if (rawUrl.isEmpty ||
        uri == null ||
        !(uri.scheme == 'http' || uri.scheme == 'https')) {
      yield WakeProgress(
        status: 'failed',
        message: 'Invalid $label Webhook URL. Tap Power Setup (bolt icon).',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield WakeProgress(
      status: 'sending_magic_packet',
      message: 'Triggering $label webhook...',
    );

    try {
      final headers = <String, String>{'Content-Type': 'application/json'};
      if (device.webhookBearerToken.trim().isNotEmpty) {
        headers['Authorization'] = 'Bearer ${device.webhookBearerToken.trim()}';
      }
      final resp = await http
          .post(
            uri,
            headers: headers,
            body: jsonEncode({
              'action': 'power_on',
              'host_id': device.hostId,
              'device_id': device.deviceId,
            }),
          )
          .timeout(const Duration(seconds: 8));
      if (resp.statusCode >= 400) {
        yield WakeProgress(
          status: 'failed',
          message: 'Webhook failed (${resp.statusCode}).',
          isError: true,
          isDone: true,
        );
        return;
      }
    } catch (e) {
      yield WakeProgress(
        status: 'failed',
        message: 'Webhook error: $e',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield WakeProgress(
      status: 'host_booting',
      message: '$label triggered! Laptop booting — tap Connect in ~20s.',
      isDone: true,
    );
  }
}
