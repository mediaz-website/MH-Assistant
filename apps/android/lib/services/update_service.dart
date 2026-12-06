import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';

/// Downloads the latest APK with streaming % progress, validates it, and launches installer.
class AppUpdateService {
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

  static Future<String> downloadAndInstallUpdate(
    String hostUrl, {
    void Function(double progress)? onProgress,
  }) async {
    final base = relayToHttpBase(hostUrl);
    final uri = Uri.parse('$base/api/app-update.apk');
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
