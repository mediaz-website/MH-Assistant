import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

/// Downloads the latest APK with streaming % progress, validates it, and launches installer.
class AppUpdateService {
  static const String appVersion = '2.40';
  static const String defaultRelayUrl = 'wss://relay.mediazhub.com';
  static const String cloudflareHttpBase = 'https://relay.mediazhub.com';
  static const String githubLatestReleaseApi =
      'https://api.github.com/repos/mediaz-website/MH-Assistant/releases/latest';

  static bool isNewerVersion(String remoteVer, String localVer) {
    List<int> parts(String v) => v
        .trim()
        .replaceFirst(RegExp(r'^[vV]'), '')
        .split('.')
        .map((e) => int.tryParse(e.replaceAll(RegExp(r'[^0-9]'), '')) ?? 0)
        .toList();
    final r = parts(remoteVer);
    final l = parts(localVer);
    final len = r.length > l.length ? r.length : l.length;
    for (var i = 0; i < len; i++) {
      final rv = i < r.length ? r[i] : 0;
      final lv = i < l.length ? l[i] : 0;
      if (rv > lv) return true;
      if (rv < lv) return false;
    }
    return false;
  }

  /// Check LAN host first (when provided), then Cloudflare R2, then GitHub Releases.
  /// NEVER claim "Already up to date" unless a server actually returned a valid published APK version.
  static Future<Map<String, dynamic>> checkForUpdate({String? hostUrl}) async {
    final candidates = <String>[];
    if (hostUrl != null && hostUrl.trim().isNotEmpty) {
      final base = relayToHttpBase(hostUrl);
      candidates.add(base);
    }
    if (!candidates.contains(cloudflareHttpBase)) {
      candidates.add(cloudflareHttpBase);
    }
    String latestSeenVersion = '';
    bool anyReachable = false;
    bool sawValidPublishedApk = false;
    for (final base in candidates) {
      try {
        final resp = await http
            .get(Uri.parse('$base/api/app-version'))
            .timeout(const Duration(seconds: 6));
        if (resp.statusCode == 200) {
          anyReachable = true;
          final data = jsonDecode(resp.body) as Map<String, dynamic>;
          final avail = data['available'] == true;
          final remoteVer = (data['version'] ?? '').toString().trim();
          if (avail && remoteVer.isNotEmpty) {
            sawValidPublishedApk = true;
            if (latestSeenVersion.isEmpty || isNewerVersion(remoteVer, latestSeenVersion)) {
              latestSeenVersion = remoteVer;
            }
            if (isNewerVersion(remoteVer, appVersion)) {
              final rawPath = (data['apk_url'] ?? data['apk_path'] ?? '/api/app-update.apk').toString();
              final apkUrl = rawPath.startsWith('http') ? rawPath : '$base$rawPath';
              return {
                'updateAvailable': true,
                'reachable': true,
                'remoteVersion': remoteVer,
                'apkUrl': apkUrl,
                'message': 'New update available: v$remoteVer',
              };
            }
          }
        }
      } catch (_) {}
    }
    // Fallback: check GitHub latest release for a downloadable APK asset
    try {
      final ghResp = await http
          .get(
            Uri.parse(githubLatestReleaseApi),
            headers: const {'Accept': 'application/vnd.github+json'},
          )
          .timeout(const Duration(seconds: 6));
      if (ghResp.statusCode == 200) {
        anyReachable = true;
        final gh = jsonDecode(ghResp.body) as Map<String, dynamic>;
        final tag = (gh['tag_name'] ?? '').toString().replaceFirst(RegExp(r'^[vV]'), '').trim();
        final assets = (gh['assets'] as List<dynamic>?) ?? const [];
        String apkUrl = '';
        for (final a in assets) {
          if (a is Map && (a['name'] ?? '').toString().toLowerCase().endsWith('.apk')) {
            apkUrl = (a['browser_download_url'] ?? '').toString();
            break;
          }
        }
        if (apkUrl.isNotEmpty && tag.isNotEmpty) {
          sawValidPublishedApk = true;
          if (latestSeenVersion.isEmpty || isNewerVersion(tag, latestSeenVersion)) {
            latestSeenVersion = tag;
          }
          if (isNewerVersion(tag, appVersion)) {
            return {
              'updateAvailable': true,
              'reachable': true,
              'remoteVersion': tag,
              'apkUrl': apkUrl,
              'message': 'New GitHub update available: v$tag',
            };
          }
        }
      }
    } catch (_) {}
    // Fallback: query Cloudflare Relay update-hub for live host LAN URL + version
    final hubInfo = await resolveUpdateInfoFromRelay();
    if (hubInfo.isNotEmpty) {
      anyReachable = true;
      final remoteVer = (hubInfo['version'] ?? '').toString().trim();
      final apkAvail = hubInfo['apk_available'] == true;
      final apkUrl = (hubInfo['apk_url'] ?? '').toString();
      final lanUrl = (hubInfo['lan_url'] ?? '').toString();
      final resolvedUrl = apkUrl.isNotEmpty
          ? apkUrl
          : (lanUrl.isNotEmpty ? '${relayToHttpBase(lanUrl)}/api/app-update.apk' : '');
      if (apkAvail && resolvedUrl.isNotEmpty && remoteVer.isNotEmpty) {
        sawValidPublishedApk = true;
        if (latestSeenVersion.isEmpty || isNewerVersion(remoteVer, latestSeenVersion)) {
          latestSeenVersion = remoteVer;
        }
        if (isNewerVersion(remoteVer, appVersion)) {
          return {
            'updateAvailable': true,
            'reachable': true,
            'remoteVersion': remoteVer,
            'apkUrl': resolvedUrl,
            'message': 'New update available: v$remoteVer',
          };
        }
      }
    }
    return {
      'updateAvailable': false,
      'reachable': anyReachable && sawValidPublishedApk,
      'remoteVersion': sawValidPublishedApk ? latestSeenVersion : appVersion,
      'apkUrl': '',
      'message': sawValidPublishedApk
          ? 'Already up to date (v$appVersion)'
          : (anyReachable
              ? 'No published APK found on update server (installed: v$appVersion). Connect to your Windows PC on the same Wi-Fi or install from Desktop.'
              : 'Update server unreachable (installed: v$appVersion). Connect to PC or same Wi-Fi and try again.'),
    };
  }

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

  /// Query Cloudflare Relay (`update-hub`) for full update info map.
  static Future<Map<String, dynamic>> resolveUpdateInfoFromRelay({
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
      return info;
    } catch (_) {
      return {};
    } finally {
      await ch?.sink.close();
    }
  }

  /// Query Cloudflare Relay (`update-hub`) for the live host LAN URL serving the latest APK.
  static Future<String?> resolveUpdateUrlFromRelay({
    String relayUrl = defaultRelayUrl,
  }) async {
    final info = await resolveUpdateInfoFromRelay(relayUrl: relayUrl);
    final apkUrl = (info['apk_url'] as String?) ?? '';
    if (apkUrl.isNotEmpty) return apkUrl;
    final lanUrl = (info['lan_url'] as String?) ?? '';
    if (lanUrl.isNotEmpty) return '${relayToHttpBase(lanUrl)}/api/app-update.apk';
    return null;
  }

  static Future<String> downloadAndInstallUpdate(
    String? hostUrl, {
    String? fallbackUrl,
    void Function(double progress)? onProgress,
  }) async {
    final check = await checkForUpdate(hostUrl: hostUrl ?? fallbackUrl);
    if (check['updateAvailable'] != true) {
      return (check['message'] ?? 'Already Updated (v$appVersion)').toString();
    }
    String? resolved = (check['apkUrl'] ?? '').toString();
    if (resolved.isEmpty) {
      resolved = await resolveUpdateUrlFromRelay();
    }
    if (resolved == null || resolved.isEmpty) {
      final candidate = (hostUrl != null && hostUrl.trim().isNotEmpty)
          ? hostUrl.trim()
          : (fallbackUrl ?? '').trim();
      if (candidate.isEmpty) {
        return 'Already Updated (v$appVersion)';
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
          await client.send(request).timeout(const Duration(seconds: 10));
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
      return await installApkFile(apkFile);
    } finally {
      client.close();
    }
  }

  static Future<String> installApkBytes(Uint8List bytes) async {
    final dir = await getTemporaryDirectory();
    final apkFile = File('${dir.path}/mh_update.apk');
    await apkFile.writeAsBytes(bytes, flush: true);
    final isZipApk = bytes.length > 1000000 && bytes[0] == 0x50 && bytes[1] == 0x4B;
    if (!isZipApk) {
      await apkFile.delete();
      throw Exception('Downloaded relay update is not a valid APK (${bytes.length} bytes).');
    }
    return installApkFile(apkFile);
  }

  static Future<String> installApkFile(File apkFile) async {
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
  }
}
