import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'package:http/http.dart' as http;
import '../models/device.dart';

enum PairingFlowState {
  idle,
  scanning,
  validatingQr,
  sendingRequest,
  waitingForApproval,
  approved,
  savingCredentials,
  authenticating,
  connected,
  failed,
}

class PairingResult {
  final bool ok;
  final String status;
  final String message;
  final String? token;
  final String? hostId;
  final String? hostName;
  final String? relayUrl;

  const PairingResult({
    required this.ok,
    required this.status,
    required this.message,
    this.token,
    this.hostId,
    this.hostName,
    this.relayUrl,
  });
}

/// Unified Android <-> Windows secure HTTP pairing handshake service.
class PairingService {
  final http.Client _client;

  PairingService({http.Client? client}) : _client = client ?? http.Client();

  /// Generate a cryptographically secure random request nonce bound to this pairing attempt.
  static String generateNonce() {
    final rng = Random.secure();
    final bytes = List<int>.generate(24, (_) => rng.nextInt(256));
    return base64UrlEncode(bytes).replaceAll('=', '');
  }

  /// Convert a WebSocket relay URL (`ws://` / `wss://`) into an HTTP base URL.
  static String relayUrlToHttpBase(String relayUrl) {
    final trimmed = relayUrl.trim().replaceAll(RegExp(r'/$'), '');
    if (trimmed.startsWith('wss://')) {
      return 'https://${trimmed.substring(6)}';
    }
    if (trimmed.startsWith('ws://')) {
      return 'http://${trimmed.substring(5)}';
    }
    if (trimmed.startsWith('https://') || trimmed.startsWith('http://')) {
      return trimmed;
    }
    return 'http://$trimmed';
  }

  /// Validate a parsed QR / deep-link pairing payload before making any network request.
  static String? validatePayload(PairingPayload? payload) {
    if (payload == null) {
      return 'Invalid QR code — scan the QR shown in MH Assistant on your Windows PC.';
    }
    if (payload.hostId.trim().isEmpty ||
        payload.pairingCode.trim().isEmpty ||
        payload.relayUrl.trim().isEmpty) {
      return 'Incomplete QR code — please refresh the QR on your Windows PC.';
    }
    return null;
  }

  static const String cloudflarePairingBase = 'https://relay.mediazhub.com';

  Future<PairingResult> submitPairingRequest({
    required String relayUrl,
    required String deviceId,
    required String deviceName,
    required String pairingCode,
    required String requestNonce,
  }) async {
    final candidates = <String>[relayUrlToHttpBase(relayUrl)];
    if (!candidates.contains(cloudflarePairingBase)) {
      candidates.add(cloudflarePairingBase);
    }

    PairingResult? lastFailure;
    for (final base in candidates) {
      final uri = Uri.parse('$base/api/pairing/request');
      try {
        final resp = await _client
            .post(
              uri,
              headers: const {'Content-Type': 'application/json'},
              body: jsonEncode({
                'device_id': deviceId,
                'device_name': deviceName,
                'pairing_code': pairingCode.trim().toUpperCase(),
                'request_nonce': requestNonce,
              }),
            )
            .timeout(const Duration(seconds: 4));

        final map = _tryDecode(resp.body);
        if (resp.statusCode == 200 && map['ok'] == true) {
          final st = (map['status'] as String?) ?? 'awaiting_approval';
          final tok = ((map['token'] as String?) ?? '').trim();
          if (st == 'approved' && tok.isNotEmpty && !tok.startsWith('paired-')) {
            return PairingResult(
              ok: true,
              status: 'approved',
              message: 'Paired! Connecting...',
              token: tok,
              hostId: map['host_id'] as String?,
              hostName: map['host_name'] as String?,
              relayUrl: map['relay_url'] as String?,
            );
          }
          return PairingResult(
            ok: true,
            status: st,
            message: 'Pairing request sent. Please approve this device on your Windows PC.',
            hostId: map['host_id'] as String?,
            hostName: map['host_name'] as String?,
            relayUrl: map['relay_url'] as String?,
          );
        }
        if (resp.statusCode == 403) {
          return const PairingResult(
            ok: false,
            status: 'blocked',
            message: 'This device is blocked on the Windows PC.',
          );
        }
        if (resp.statusCode == 429) {
          return const PairingResult(
            ok: false,
            status: 'rate_limited',
            message: 'Too many pairing attempts. Please wait a minute and try again.',
          );
        }
        if (resp.statusCode == 401) {
          lastFailure = const PairingResult(
            ok: false,
            status: 'invalid_code',
            message: 'Invalid, expired, or offline pairing code.',
          );
          continue;
        }
        lastFailure = PairingResult(
          ok: false,
          status: 'error',
          message: (map['detail'] as String?) ?? 'Pairing request failed (HTTP ${resp.statusCode}).',
        );
      } on TimeoutException {
        lastFailure = const PairingResult(
          ok: false,
          status: 'timeout',
          message: 'Host unavailable — timed out connecting to Windows PC.',
        );
      } catch (_) {
        lastFailure = const PairingResult(
          ok: false,
          status: 'network_error',
          message: 'Network unavailable — could not reach the Windows PC.',
        );
      }
    }
    return lastFailure ??
        const PairingResult(
          ok: false,
          status: 'network_error',
          message: 'Could not reach Windows PC or Cloudflare Relay.',
        );
  }

  Future<PairingResult> checkPairingStatus({
    required String relayUrl,
    required String deviceId,
    required String requestNonce,
  }) async {
    final base = relayUrlToHttpBase(relayUrl);
    final uri = Uri.parse(
      '$base/api/pairing/status/${Uri.encodeComponent(deviceId)}?request_nonce=${Uri.encodeQueryComponent(requestNonce)}',
    );
    try {
      final resp = await _client.get(uri).timeout(const Duration(seconds: 8));
      final map = _tryDecode(resp.body);
      if (resp.statusCode == 403) {
        final detail = (map['detail'] as String?) ?? 'Device blocked or request mismatch.';
        final isBlocked = detail.toLowerCase().contains('blocked');
        return PairingResult(
          ok: false,
          status: isBlocked ? 'blocked' : 'forbidden',
          message: detail,
        );
      }
      if (resp.statusCode != 200) {
        return PairingResult(
          ok: false,
          status: 'error',
          message: 'Status check failed (HTTP ${resp.statusCode}).',
        );
      }
      final status = (map['status'] as String?) ?? 'expired_or_unknown';
      if (status == 'approved') {
        final token = ((map['token'] as String?) ?? '').trim();
        if (token.isEmpty || token.startsWith('paired-')) {
          return const PairingResult(
            ok: false,
            status: 'invalid_credential',
            message: 'Windows host returned an invalid device credential.',
          );
        }
        return PairingResult(
          ok: true,
          status: 'approved',
          message: 'Approved by Windows PC.',
          token: token,
          hostId: map['host_id'] as String?,
          hostName: map['host_name'] as String?,
          relayUrl: map['relay_url'] as String?,
        );
      }
      if (status == 'awaiting_approval') {
        return const PairingResult(
          ok: true,
          status: 'awaiting_approval',
          message: 'Pairing request sent. Please approve this device on your Windows PC.',
        );
      }
      if (status == 'rejected') {
        return const PairingResult(
          ok: false,
          status: 'rejected',
          message: 'Pairing request was rejected on the Windows PC.',
        );
      }
      return const PairingResult(
        ok: false,
        status: 'expired',
        message: 'Pairing request expired. Please scan a fresh QR code.',
      );
    } on TimeoutException {
      return const PairingResult(
        ok: false,
        status: 'network_retry',
        message: 'Waiting for Windows PC response...',
      );
    } catch (_) {
      return const PairingResult(
        ok: false,
        status: 'network_retry',
        message: 'Reconnecting to Windows PC...',
      );
    }
  }

  Future<bool> acknowledgeDelivery({
    required String relayUrl,
    required String deviceId,
    required String requestNonce,
  }) async {
    final base = relayUrlToHttpBase(relayUrl);
    final uri = Uri.parse('$base/api/pairing/ack');
    try {
      final resp = await _client
          .post(
            uri,
            headers: const {'Content-Type': 'application/json'},
            body: jsonEncode({
              'device_id': deviceId,
              'request_nonce': requestNonce,
            }),
          )
          .timeout(const Duration(seconds: 6));
      return resp.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  Future<bool> verifyCredential({
    required String relayUrl,
    required String deviceId,
    required String token,
  }) async {
    if (token.trim().isEmpty || token.startsWith('paired-')) return false;
    final base = relayUrlToHttpBase(relayUrl);
    final uri = Uri.parse('$base/api/pairing/verify');
    try {
      final resp = await _client
          .post(
            uri,
            headers: const {'Content-Type': 'application/json'},
            body: jsonEncode({
              'device_id': deviceId,
              'token': token,
            }),
          )
          .timeout(const Duration(seconds: 8));
      return resp.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  static Map<String, dynamic> _tryDecode(String body) {
    try {
      final v = jsonDecode(body);
      if (v is Map<String, dynamic>) return v;
    } catch (_) {}
    return {};
  }
}
