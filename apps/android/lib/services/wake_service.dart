import 'dart:convert';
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

  static Stream<WakeProgress> powerOnDevice(PairedDevice device) async* {
    if (device.wolCapability == 'not_supported' && device.macAddress.isEmpty) {
      yield const WakeProgress(
        status: 'not_supported',
        message: 'WoL not supported on this laptop configuration.',
        isError: true,
        isDone: true,
      );
      return;
    }

    yield const WakeProgress(
      status: 'sending_magic_packet',
      message: 'Sending wake request...',
    );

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
}
