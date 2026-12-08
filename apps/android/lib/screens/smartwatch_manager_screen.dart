import 'package:material_ui/material_ui.dart';
import '../models/smartwatch.dart';
import '../services/smartwatch_manager.dart';
import '../theme/mh_theme.dart';

class SmartwatchManagerScreen extends StatefulWidget {
  final SmartwatchManager manager;
  final VoidCallback onStartVoice;
  final VoidCallback onStopVoice;
  final VoidCallback onEmergencyStop;

  const SmartwatchManagerScreen({
    super.key,
    required this.manager,
    required this.onStartVoice,
    required this.onStopVoice,
    required this.onEmergencyStop,
  });

  @override
  State<SmartwatchManagerScreen> createState() => _SmartwatchManagerScreenState();
}

class _SmartwatchManagerScreenState extends State<SmartwatchManagerScreen> {
  @override
  void initState() {
    super.initState();
    widget.manager.addListener(_onChanged);
    if (widget.manager.devices.isEmpty) {
      widget.manager.scanWatches();
    }
  }

  void _onChanged() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    widget.manager.removeListener(_onChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final mgr = widget.manager;
    final pref = mgr.preferredWatch;
    final phone = mgr.phoneInfo;
    final phoneLabel = phone.isNotEmpty
        ? '${phone['manufacturer'] ?? ''} ${phone['model'] ?? ''} (Android ${phone['androidVersion'] ?? ''})'
        : 'Android Phone Bridge Ready';

    return Scaffold(
      appBar: AppBar(
        title: const Text('Smartwatch & Device Manager'),
        actions: [
          IconButton(
            tooltip: mgr.isScanning ? 'Stop Scan' : 'Scan Nearby Watches',
            onPressed: mgr.isScanning ? mgr.stopScan : mgr.scanWatches,
            icon: Icon(mgr.isScanning ? Icons.stop : Icons.bluetooth_searching),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          // Phone Bridge Info
          MhSurfaceCard(
            child: Row(
              children: [
                const Icon(Icons.smartphone, color: Colors.lightBlueAccent),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('ANDROID PHONE BRIDGE', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: MhTheme.mutedGrey)),
                      const SizedBox(height: 2),
                      Text(phoneLabel.trim(), style: const TextStyle(fontWeight: FontWeight.w700)),
                      const Text(
                        'Supports Wear OS, BLE GATT, Bluetooth Audio & Notification Actions',
                        style: TextStyle(fontSize: 11, color: MhTheme.mutedGrey),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),

          // Preferred Smartwatch & Wrist Controls
          MhSurfaceCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      Icons.watch,
                      color: pref != null && pref.isConnected ? Colors.greenAccent : Colors.white70,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            pref != null ? 'Preferred: ${pref.name}' : 'No Smartwatch Selected',
                            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
                          ),
                          Text(
                            pref != null
                                ? '${pref.brand} • ${pref.connectionLabel} • ${pref.compatibilityStatus}'
                                : 'Scan below to pair Samsung, Pixel, OnePlus, Noise, Fire-Boltt, boAt, Amazfit, Redmi, Realme watches',
                            style: const TextStyle(fontSize: 12, color: MhTheme.mutedGrey),
                          ),
                        ],
                      ),
                    ),
                    if (pref?.batteryLevel != null)
                      Chip(
                        avatar: const Icon(Icons.battery_std, size: 15),
                        label: Text('${pref!.batteryLevel}%'),
                      ),
                  ],
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    FilledButton.icon(
                      onPressed: () {
                        mgr.postWatchControls(isRecording: true);
                        widget.onStartVoice();
                      },
                      icon: const Icon(Icons.mic, size: 18),
                      label: const Text('Start Voice'),
                    ),
                    OutlinedButton.icon(
                      onPressed: () {
                        mgr.postWatchControls(isRecording: false);
                        widget.onStopVoice();
                      },
                      icon: const Icon(Icons.stop_circle_outlined, size: 18),
                      label: const Text('Stop AI'),
                    ),
                    OutlinedButton.icon(
                      onPressed: () {
                        mgr.postWatchControls(isRecording: false);
                        widget.onEmergencyStop();
                      },
                      icon: const Icon(Icons.emergency, color: Colors.redAccent, size: 18),
                      label: const Text('Emergency Stop'),
                    ),
                    OutlinedButton.icon(
                      onPressed: () => mgr.postAiReplyToWatch(
                        'MH Assistant Watch',
                        'Watch connected! Tap Reply by Voice to operate your laptop.',
                      ),
                      icon: const Icon(Icons.notifications_active_outlined, size: 18),
                      label: const Text('Sync Watch Controls'),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),

          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'NEARBY & PAIRED DEVICES (${mgr.devices.length})',
                style: Theme.of(context).textTheme.labelMedium?.copyWith(
                      letterSpacing: 1.1,
                      color: MhTheme.mutedGrey,
                      fontWeight: FontWeight.w700,
                    ),
              ),
              TextButton.icon(
                onPressed: mgr.isScanning ? mgr.stopScan : mgr.scanWatches,
                icon: mgr.isScanning
                    ? const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.refresh, size: 16),
                label: Text(mgr.isScanning ? 'Scanning BLE...' : 'Scan Watches'),
              ),
            ],
          ),
          const SizedBox(height: 8),

          if (mgr.permissionRequired)
            MhSurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Bluetooth & Notification Permissions Required', style: TextStyle(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 4),
                  const Text('Allow Bluetooth Scan/Connect to discover nearby smartwatches.', style: TextStyle(color: MhTheme.mutedGrey, fontSize: 12)),
                  const SizedBox(height: 8),
                  FilledButton(onPressed: mgr.scanWatches, child: const Text('Grant & Scan')),
                ],
              ),
            )
          else if (mgr.devices.isEmpty)
            const MhSurfaceCard(
              child: Text(
                'No watches discovered yet. Turn on Bluetooth and tap "Scan Watches".',
                style: TextStyle(color: MhTheme.mutedGrey),
              ),
            )
          else
            ...mgr.devices.map((dev) => _buildDeviceCard(context, dev, mgr)),
        ],
      ),
    );
  }

  Widget _buildDeviceCard(BuildContext context, SmartwatchDevice dev, SmartwatchManager mgr) {
    final isPref = mgr.preferredWatch?.address == dev.address;
    final caps = dev.capabilities;
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: MhSurfaceCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  dev.isConnected ? Icons.watch : Icons.bluetooth,
                  color: dev.isConnected ? Colors.greenAccent : MhTheme.mutedGrey,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${dev.name} ${isPref ? "★" : ""}',
                        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                      ),
                      Text(
                        '${dev.brand} • ${dev.model} • ${dev.connectionLabel}',
                        style: const TextStyle(fontSize: 11, color: MhTheme.mutedGrey),
                      ),
                    ],
                  ),
                ),
                if (dev.batteryLevel != null)
                  Text('${dev.batteryLevel}%', style: const TextStyle(fontWeight: FontWeight.w700, color: Colors.greenAccent)),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: [
                _capChip('Watch App', caps.watchAppInstallSupported),
                _capChip('Mic', caps.microphoneInputSupported),
                _capChip('Speaker', caps.speakerOutputSupported),
                _capChip('Notifications', caps.notificationActionsSupported),
                _capChip('Media', caps.mediaControlSupported),
                _capChip('Battery', caps.batteryStatusSupported),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                FilledButton(
                  onPressed: () => mgr.connectWatch(dev),
                  child: Text(dev.isConnected ? 'Inspect GATT' : 'Connect'),
                ),
                const SizedBox(width: 8),
                OutlinedButton(
                  onPressed: () => mgr.selectPreferredWatch(dev),
                  child: Text(isPref ? 'Preferred ✓' : 'Set Preferred'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _capChip(String label, bool enabled) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: enabled ? Colors.greenAccent.withValues(alpha: 0.14) : Colors.white.withValues(alpha: 0.05),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: enabled ? Colors.greenAccent.withValues(alpha: 0.4) : MhTheme.borderDark,
        ),
      ),
      child: Text(
        '${enabled ? "✓" : "○"} $label',
        style: TextStyle(
          fontSize: 10,
          color: enabled ? Colors.greenAccent : MhTheme.mutedGrey,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }
}
