import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

/// Downloads the latest APK with streaming % progress, validates it, and launches installer.
class AppUpdateService {
  static const String appVersion = '2.02';
  static const String defaultRelayUrl = 'wss://relay.mediazhub.com';

  static String relayToHttpBase(String relayUrl) {
    final trimmed = relayUrl.trim().replaceAll(RegExp(r'/$'), '');
    if (trimmed.startsWith('wss://')) {
      return 'https://${trimmed.substring(6)}';
    }
    if (trimmed.startsWith('ws://')) {
      return 'http://${trimmed.substring(5)}';
    }
    if (!trimmed.startsWith('http://') && !trimmed.startsWith('https://')) {
      return 'http://$trimmed';
    }
    return trimmed;
  }

  /// Query Cloudflare Relay (`update-hub`) for the live host LAN URL serving the latest APK.
  static Future<String?> resolveUpdateUrlFromRelay({
    String relayUrl = defaultRelayUrl,
  }) async {
    WebSocketChannel? ch;
    try {
      final sender =
          'upd-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}';
      final base = relayUrl.trim().replaceAll(RegExp(r'/$'), '');
      ch = WebSocketChannel.connect(Uri.parse('$base/ws/$sender'));
      ch.sink.add(jsonEncode({
        'msg_type': 'auth',
        'sender_id': sender,
        'target_id': 'relay',
        'payload': {'token': sender},
      }));

      final completer = Completer<Map<String, dynamic>>();
      final sub = ch.stream.listen(
        (raw) {
          if (raw is! String || completer.isCompleted) return;
          final msg = jsonDecode(raw) as Map<String, dynamic>;
          final mt = msg['msg_type'];
          if (mt == 'auth_ok') {
            ch?.sink.add(jsonEncode({
              'msg_type': 'update_lookup',
              'sender_id': sender,
              'target_id': 'update-hub',
              'payload': <String, dynamic>{},
            }));
          } else if (mt == 'update_info') {
            completer.complete(
              (msg['payload'] as Map<String, dynamic>?) ?? {},
            );
          }
        },
        onError: (_) {
          if (!completer.isCompleted) completer.complete({});
        },
      );

      final info = await completer.future
          .timeout(const Duration(seconds: 5), onTimeout: () => {});
      await sub.cancel();
      final apkUrl = (info['apk_url'] as String?) ?? '';
      if (apkUrl.isNotEmpty) return apkUrl;
      final lanUrl = (info['lan_url'] as String?) ?? '';
      if (lanUrl.isNotEmpty) return '${relayToHttpBase(lanUrl)}/api/app-update.apk';
      return null;
    } catch (_) {
      return null;
    } finally {
      await ch?.sink.close();
    }
  }

  static Future<String> downloadAndInstallUpdate(
    String? hostUrl, {
    String? fallbackUrl,
    void Function(double progress)? onProgress,
  }) async {
    String? resolved = await resolveUpdateUrlFromRelay();
    if (resolved == null || resolved.isEmpty) {
      final candidate = (hostUrl != null && hostUrl.trim().isNotEmpty)
          ? hostUrl.trim()
          : (fallbackUrl ?? '').trim();
      if (candidate.isEmpty || candidate.contains('relay.mediazhub.com')) {
        throw Exception(
          'No live Update Server found on Cloudflare Relay. Make sure your build PC is running MH-Assistant on the same Wi-Fi.',
        );
      }
      final base = relayToHttpBase(candidate);
      resolved = base.endsWith('/api/app-update.apk')
          ? base
          : '$base/api/app-update.apk';
    }
    final uri = Uri.parse(resolved);
    final client = http.Client();
    try {
      final request = http.Request('GET', uri);
      final response =
          await client.send(request).timeout(const Duration(seconds: 60));
      if (response.statusCode != 200) {
        throw Exception(
          'Host returned HTTP ${response.statusCode}. Use your Windows PC LAN URL (e.g. http://192.168.1.5:8765).',
        );
      }

      final total = response.contentLength ?? 0;
      var received = 0;

      final dir = await getTemporaryDirectory();
      final apkFile = File('${dir.path}/mh_update.apk');
      final sink = apkFile.openWrite();

      await for (final chunk in response.stream) {
        sink.add(chunk);
        received += chunk.length;
        if (total > 0 && onProgress != null) {
          onProgress((received / total).clamp(0.0, 1.0));
        }
      }
      await sink.flush();
      await sink.close();

      final size = await apkFile.length();
      final header = await apkFile.openRead(0, 2).first;
      final isZipApk =
          size > 1000000 && header.length >= 2 && header[0] == 0x50 && header[1] == 0x4B;
      if (!isZipApk) {
        await apkFile.delete();
        throw Exception(
          'Downloaded file is not a valid APK ($size bytes). Use your Windows PC LAN URL (e.g. http://192.168.1.5:8765).',
        );
      }

      onProgress?.call(1.0);
      final installPerm = await Permission.requestInstallPackages.status;
      if (!installPerm.isGranted) {
        final req = await Permission.requestInstallPackages.request();
        if (!req.isGranted) {
          throw Exception(
            'Please allow "Install unknown apps" permission for MH Assistant in Android Settings.',
          );
        }
      }
      final result = await OpenFilex.open(
        apkFile.path,
        type: 'application/vnd.android.package-archive',
      );
      if (result.type != ResultType.done) {
        throw Exception('Could not open APK installer: ${result.message}');
      }
      return result.message;
    } finally {
      client.close();
    }
  }
}
