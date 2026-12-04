import 'package:material_ui/material_ui.dart';
import 'package:permission_handler/permission_handler.dart';
import '../models/device.dart';
import '../services/permission_service.dart';
import '../theme/mh_theme.dart';

class SettingsScreen extends StatefulWidget {
  final List<PairedDevice> devices;
  final bool darkMode;
  final bool largeTargets;
  final double textScale;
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

  @override
  void initState() {
    super.initState();
    _refreshMic();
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
      ],
    );
  }
}
