import 'dart:io';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';

/// Downloads the latest APK from the Windows host relay and launches Android installer.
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

  static Future<String> downloadAndInstallUpdate(String relayUrl) async {
    final base = relayToHttpBase(relayUrl);
    final uri = Uri.parse('$base/api/app-update.apk');
    final resp = await http.get(uri).timeout(const Duration(seconds: 45));
    if (resp.statusCode != 200) {
      throw Exception('Host returned HTTP ${resp.statusCode}');
    }

    final dir = await getTemporaryDirectory();
    final apkFile = File('${dir.path}/mh_update.apk');
    await apkFile.writeAsBytes(resp.bodyBytes, flush: true);

    final result = await OpenFilex.open(apkFile.path);
    return result.message;
  }
}
