import 'package:material_ui/material_ui.dart';
import 'package:permission_handler/permission_handler.dart';

/// Handles runtime permissions with explicit user rationale before OS prompts.
class PermissionService {
  static Future<PermissionStatus> microphoneStatus() async {
    return Permission.microphone.status;
  }

  /// Shows a clear rationale dialog before requesting microphone permission.
  static Future<bool> requestMicrophoneWithRationale(BuildContext context) async {
    final current = await Permission.microphone.status;
    if (current.isGranted) return true;

    if (!context.mounted) return false;
    final proceed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Microphone Permission'),
        content: const Text(
          'MH Assistant only captures audio when you intentionally tap or hold '
          'Push-to-Talk in Voice Assistant (Phase 5). It never listens silently '
          'in the background.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Not Now'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Continue'),
          ),
        ],
      ),
    );

    if (proceed != true) return false;
    final result = await Permission.microphone.request();
    if (result.isPermanentlyDenied && context.mounted) {
      await openAppSettings();
    }
    return result.isGranted;
  }
}
