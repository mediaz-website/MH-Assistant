import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:permission_handler/permission_handler.dart';
import '../models/app_preferences.dart';
import '../models/device.dart';
import '../services/permission_service.dart';
import '../services/update_service.dart';
import '../theme/mh_theme.dart';

class SettingsScreen extends StatefulWidget {
  final List<PairedDevice> devices;
  final bool darkMode;
  final bool largeTargets;
  final double textScale;
  final String? suggestedUpdateUrl;
  final AppPreferences prefs;
  final ValueChanged<AppPreferences>? onUpdatePrefs;
  final ValueChanged<bool> onToggleDarkMode;
  final ValueChanged<bool> onToggleLargeTargets;
  final ValueChanged<double> onChangeTextScale;
  final ValueChanged<PairedDevice> onRevokeDevice;
  final VoidCallback onSignOutAll;

  const SettingsScreen({
    super.key,
    required this.devices,
    required this.darkMode,
    required this.largeTargets,
    required this.textScale,
    this.suggestedUpdateUrl,
    this.prefs = const AppPreferences(),
    this.onUpdatePrefs,
    required this.onToggleDarkMode,
    required this.onToggleLargeTargets,
    required this.onChangeTextScale,
    required this.onRevokeDevice,
    required this.onSignOutAll,
  });

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  PermissionStatus _micStatus = PermissionStatus.denied;
  bool _updating = false;
  double _updateProgress = 0.0;
  late final TextEditingController _updateUrlController;

  @override
  void initState() {
    super.initState();
    _updateUrlController = TextEditingController(
      text: widget.suggestedUpdateUrl ?? 'http://172.20.10.2:8765',
    );
    _refreshMic();
  }

  @override
  void didUpdateWidget(covariant SettingsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.suggestedUpdateUrl != null &&
        widget.suggestedUpdateUrl != oldWidget.suggestedUpdateUrl) {
      _updateUrlController.text = widget.suggestedUpdateUrl!;
    }
  }

  @override
  void dispose() {
    _updateUrlController.dispose();
    super.dispose();
  }

  Future<void> _runSelfUpdate() async {
    final url = _updateUrlController.text.trim();
    if (url.isEmpty) return;
    setState(() {
      _updating = true;
      _updateProgress = 0.0;
    });
    try {
      await AppUpdateService.downloadAndInstallUpdate(
        url,
        onProgress: (p) {
          if (mounted) setState(() => _updateProgress = p);
        },
      );
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Update Downloaded (100%)'),
          content: const Text(
            'The installer was launched. Once installation completes, you can restart the app now or later.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: const Text('Restart Later'),
            ),
            FilledButton(
              onPressed: () {
                Navigator.of(ctx).pop();
                SystemNavigator.pop();
              },
              child: const Text('Restart Now'),
            ),
          ],
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Update failed: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _updating = false);
    }
  }

  Future<void> _refreshMic() async {
    try {
      final st = await PermissionService.microphoneStatus();
      if (mounted) setState(() => _micStatus = st);
    } catch (_) {
      // Ignored in widget test environments without platform channels
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Appearance & Accessibility',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Dark Monochrome Mode'),
                value: widget.darkMode,
                onChanged: widget.onToggleDarkMode,
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Large Touch Targets'),
                subtitle: const Text('Increases button height for accessibility'),
                value: widget.largeTargets,
                onChanged: widget.onToggleLargeTargets,
              ),
              const SizedBox(height: 6),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text('Text Size Scale'),
                  Text('${widget.textScale.toStringAsFixed(2)}x'),
                ],
              ),
              Slider(
                min: 1.0,
                max: 1.4,
                divisions: 4,
                value: widget.textScale,
                onChanged: widget.onChangeTextScale,
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Show Quick Actions on Home'),
                value: widget.prefs.showQuickActions,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(showQuickActions: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Show Recent Computers on Home'),
                value: widget.prefs.showRecentComputers,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(showRecentComputers: v)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Remote & Input Controls',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Show On-Screen Cursor'),
                subtitle: const Text('Displays pointer overlay when Touch is ON'),
                value: widget.prefs.showOnScreenCursor,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(showOnScreenCursor: v)),
              ),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text('Cursor Size'),
                  Text('${widget.prefs.cursorScale.toStringAsFixed(1)}x'),
                ],
              ),
              Slider(
                min: 0.6,
                max: 2.0,
                divisions: 7,
                value: widget.prefs.cursorScale,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(cursorScale: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Default Touch Mode ON'),
                value: widget.prefs.defaultTouchOn,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(defaultTouchOn: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Default Touchpad Mode ON'),
                value: widget.prefs.defaultTouchpadOn,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(defaultTouchpadOn: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Default Live Keyboard ON'),
                value: widget.prefs.defaultTypingOn,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(defaultTypingOn: v)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Voice, Language & Commands',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Enable Voice Control'),
                value: widget.prefs.enableVoiceControl,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(enableVoiceControl: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Enable Text Commands'),
                value: widget.prefs.enableTextCommands,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(enableTextCommands: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Spoken Voice Reply (TTS)'),
                value: widget.prefs.enableTtsReply,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(enableTtsReply: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Confirm Risky Commands'),
                value: widget.prefs.confirmRiskyCommands,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(confirmRiskyCommands: v)),
              ),
              const SizedBox(height: 6),
              DropdownButtonFormField<String>(
                initialValue: widget.prefs.voiceLanguage,
                decoration: const InputDecoration(
                  labelText: 'Assistant Language',
                ),
                items: const [
                  DropdownMenuItem(
                    value: 'auto',
                    child: Text('Auto (Hindi + Hinglish + English)'),
                  ),
                  DropdownMenuItem(
                    value: 'hi-IN',
                    child: Text('Hindi (hi-IN)'),
                  ),
                  DropdownMenuItem(
                    value: 'en-IN',
                    child: Text('English India (en-IN)'),
                  ),
                ],
                onChanged: (v) {
                  if (v != null) {
                    widget.onUpdatePrefs
                        ?.call(widget.prefs.copyWith(voiceLanguage: v));
                  }
                },
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Power & Sections Visibility',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Show PC Power ON/OFF Buttons'),
                value: widget.prefs.showPowerButtons,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(showPowerButtons: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Show Installed Apps Shortcut'),
                value: widget.prefs.showInstalledAppsShortcut,
                onChanged: (v) => widget.onUpdatePrefs?.call(
                    widget.prefs.copyWith(showInstalledAppsShortcut: v)),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Show Task Center Shortcut'),
                value: widget.prefs.showTaskCenterShortcut,
                onChanged: (v) => widget.onUpdatePrefs
                    ?.call(widget.prefs.copyWith(showTaskCenterShortcut: v)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Permissions & Privacy',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.mic_none),
                title: const Text('Microphone Access'),
                subtitle: Text(
                  _micStatus.isGranted
                      ? 'Granted (Push-to-Talk ready)'
                      : 'Not granted — tap to review rationale',
                ),
                trailing: OutlinedButton(
                  onPressed: () async {
                    await PermissionService.requestMicrophoneWithRationale(
                        context);
                    await _refreshMic();
                  },
                  child: Text(_micStatus.isGranted ? 'Granted' : 'Allow'),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Security & Paired Devices',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              if (widget.devices.isEmpty)
                const Text(
                  'No paired devices stored.',
                  style: TextStyle(color: MhTheme.mutedGrey),
                )
              else
                ...widget.devices.map(
                  (d) => ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text(d.hostName),
                    subtitle: Text(d.hostId),
                    trailing: TextButton(
                      onPressed: () => widget.onRevokeDevice(d),
                      child: const Text('Revoke'),
                    ),
                  ),
                ),
              const Divider(height: 24),
              SizedBox(
                width: double.infinity,
                child: OutlinedButton.icon(
                  onPressed: widget.devices.isEmpty ? null : widget.onSignOutAll,
                  icon: const Icon(Icons.logout),
                  label: const Text('Sign Out & Clear All Tokens'),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'App Updates (Over Wi-Fi)',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 6),
              const Text(
                'Download and install the latest APK directly from your Windows PC without USB.',
                style: TextStyle(color: MhTheme.mutedGrey, fontSize: 12),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: _updateUrlController,
                decoration: const InputDecoration(
                  labelText: 'Windows PC Local URL (for APK Download)',
                  hintText: 'http://192.168.1.5:8765',
                  isDense: true,
                ),
              ),
              const SizedBox(height: 10),
              if (_updating) ...[
                LinearProgressIndicator(value: _updateProgress),
                const SizedBox(height: 6),
                Text(
                  'Updating... ${(_updateProgress * 100).toStringAsFixed(0)}%',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 8),
              ],
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: _updating ? null : _runSelfUpdate,
                  icon: Icon(_updating
                      ? Icons.downloading
                      : Icons.system_update_alt),
                  label: Text(_updating
                      ? 'Updating ${(_updateProgress * 100).toStringAsFixed(0)}%'
                      : 'Update Now'),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
