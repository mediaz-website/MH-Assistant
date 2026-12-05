import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';

/// Downloads the latest APK with streaming % progress and launches Android installer.
class AppUpdateService {
  static String relayToHttpBase(String relayUrl) {
    final trimmed = relayUrl.trim().replaceAll(RegExp(r'/$'), '');
    if (trimmed.startsWith('wss://')) {
      return 'https://${trimmed.substring(6)}';
    }
    if (trimmed.startsWith('ws://')) {
      return 'http://${trimmed.substring(5)}';
    }
    return trimmed;
  }

  static Future<String> downloadAndInstallUpdate(
    String relayUrl, {
    void Function(double progress)? onProgress,
  }) async {
    final base = relayToHttpBase(relayUrl);
    final uri = Uri.parse('$base/api/app-update.apk');
    final client = http.Client();
    try {
      final request = http.Request('GET', uri);
      final response =
          await client.send(request).timeout(const Duration(seconds: 60));
      if (response.statusCode != 200) {
        throw Exception('Host returned HTTP ${response.statusCode}');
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
      onProgress?.call(1.0);

      final result = await OpenFilex.open(apkFile.path);
      return result.message;
    } finally {
      client.close();
    }
  }
}
