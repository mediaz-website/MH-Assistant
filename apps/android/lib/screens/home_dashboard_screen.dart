import 'package:material_ui/material_ui.dart';
import '../models/app_preferences.dart';
import '../models/device.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';
import '../widgets/mh_robot_3d.dart';

class HomeDashboardScreen extends StatefulWidget {
  final List<PairedDevice> devices;
  final PairedDevice? activeDevice;
  final RelayConnectionState connectionState;
  final AppPreferences prefs;
  final ValueChanged<PairedDevice> onQuickConnect;
  final VoidCallback onDisconnect;
  final VoidCallback onOpenRemote;
  final VoidCallback onOpenVoice;
  final VoidCallback onOpenTextCommand;
  final VoidCallback onOpenWake;
  final VoidCallback onOpenApps;
  final VoidCallback onOpenTasks;
  final VoidCallback onOpenSettings;
  final VoidCallback onAddComputer;
  final ValueChanged<String>? onQuickSearchCommand;

  const HomeDashboardScreen({
    super.key,
    required this.devices,
    required this.activeDevice,
    required this.connectionState,
    this.prefs = const AppPreferences(),
    required this.onQuickConnect,
    required this.onDisconnect,
    required this.onOpenRemote,
    required this.onOpenVoice,
    required this.onOpenTextCommand,
    required this.onOpenWake,
    required this.onOpenApps,
    required this.onOpenTasks,
    required this.onOpenSettings,
    required this.onAddComputer,
    this.onQuickSearchCommand,
  });

  @override
  State<HomeDashboardScreen> createState() => _HomeDashboardScreenState();
}

class _HomeDashboardScreenState extends State<HomeDashboardScreen> {
  final _searchCtrl = TextEditingController();
  String _query = '';

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final isConnected = widget.connectionState == RelayConnectionState.connected;
    final primaryDevice =
        widget.activeDevice ?? (widget.devices.isNotEmpty ? widget.devices.first : null);

    final filteredDevices = widget.devices.where((d) {
      if (_query.isEmpty) return true;
      return d.hostName.toLowerCase().contains(_query) ||
          d.hostId.toLowerCase().contains(_query);
    }).toList();

    final shortcuts = <_ShortcutDef>[
      _ShortcutDef('Remote Desktop', Icons.desktop_windows_outlined, widget.onOpenRemote, true),
      _ShortcutDef('Voice Control', Icons.mic_none_rounded, widget.onOpenVoice, widget.prefs.enableVoiceControl),
      _ShortcutDef('Text Command', Icons.terminal_rounded, widget.onOpenTextCommand, widget.prefs.enableTextCommands),
      _ShortcutDef('Wake Computer', Icons.power_settings_new_rounded, widget.onOpenWake, widget.prefs.showPowerButtons),
      _ShortcutDef('Installed Apps', Icons.apps_rounded, widget.onOpenApps, widget.prefs.showInstalledAppsShortcut),
      _ShortcutDef('Task Center', Icons.checklist_rtl_rounded, widget.onOpenTasks, widget.prefs.showTaskCenterShortcut),
    ].where((s) => s.visible && (_query.isEmpty || s.label.toLowerCase().contains(_query))).toList();

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 10, 16, 24),
      children: [
        // Android-style Search Bar
        TextField(
          controller: _searchCtrl,
          decoration: InputDecoration(
            prefixIcon: const Icon(Icons.search_rounded),
            suffixIcon: _query.isNotEmpty
                ? IconButton(
                    icon: const Icon(Icons.close_rounded, size: 18),
                    onPressed: () {
                      _searchCtrl.clear();
                      setState(() => _query = '');
                    },
                  )
                : null,
            hintText: 'Search PCs, shortcuts, or type a command...',
          ),
          onChanged: (v) => setState(() => _query = v.trim().toLowerCase()),
          onSubmitted: (v) {
            final cmd = v.trim();
            if (cmd.isNotEmpty && widget.onQuickSearchCommand != null) {
              widget.onQuickSearchCommand!(cmd);
              _searchCtrl.clear();
              setState(() => _query = '');
            }
          },
        ),
        const SizedBox(height: 14),

        // Figma Hero Card with 3D Animated Robot
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            gradient: const LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: [Color(0xFF0E1525), Color(0xFF0C152B), Color(0xFF102042)],
            ),
            border: Border.all(
              color: MhTheme.electricBlue.withValues(alpha: 0.35),
            ),
          ),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                      decoration: BoxDecoration(
                        color: MhTheme.emeraldAccent.withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: MhTheme.emeraldAccent.withValues(alpha: 0.4)),
                      ),
                      child: Text(
                        isConnected ? '● AI operator online' : '● Ready to pair',
                        style: const TextStyle(
                          color: Color(0xFF34D399),
                          fontSize: 10,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    const SizedBox(height: 10),
                    const Text(
                      'Your computer.',
                      style: TextStyle(fontSize: 19, fontWeight: FontWeight.w800, color: Colors.white),
                    ),
                    const Text(
                      'Intelligently operated.',
                      style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: MhTheme.cyanAccent),
                    ),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        FilledButton.icon(
                          onPressed: widget.onOpenVoice,
                          icon: const Icon(Icons.auto_awesome, size: 15),
                          label: const Text('Start AI', style: TextStyle(fontSize: 12)),
                        ),
                        OutlinedButton.icon(
                          onPressed: widget.onOpenRemote,
                          icon: const Icon(Icons.desktop_windows_outlined, size: 15),
                          label: const Text('Remote', style: TextStyle(fontSize: 12)),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              MhRobot3D(
                size: 108,
                state: isConnected ? 'speaking' : 'idle',
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),

        // Main 3D Connection Status Card
        Transform(
          alignment: Alignment.center,
          transform: Matrix4.identity()
            ..setEntry(3, 2, 0.001)
            ..rotateX(-0.02),
          child: MhSurfaceCard(
            child: Row(
              children: [
                AnimatedContainer(
                  duration: const Duration(milliseconds: 350),
                  width: 56,
                  height: 56,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: isConnected
                        ? MhTheme.electricBlue.withValues(alpha: 0.22)
                        : Colors.white.withValues(alpha: 0.06),
                    border: Border.all(
                      color: isConnected ? MhTheme.electricBlue : MhTheme.borderDark,
                      width: 2,
                    ),
                  ),
                  child: Icon(
                    isConnected
                        ? Icons.desktop_windows_rounded
                        : Icons.devices_other_rounded,
                    color: Colors.white,
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        isConnected
                            ? 'Connected: ${widget.activeDevice?.hostName ?? "PC"}'
                            : primaryDevice != null
                                ? primaryDevice.hostName
                                : 'No PC Paired',
                        style: const TextStyle(
                            fontSize: 16, fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        isConnected
                            ? 'Remote session ready'
                            : primaryDevice != null
                                ? 'Tap Connect to operate'
                                : 'Scan desktop QR to pair',
                        style: const TextStyle(
                            fontSize: 12, color: MhTheme.mutedGrey),
                      ),
                    ],
                  ),
                ),
                if (isConnected)
                  OutlinedButton(
                    onPressed: widget.onDisconnect,
                    child: const Text('Disconnect'),
                  )
                else
                  FilledButton(
                    onPressed: primaryDevice != null
                        ? () => widget.onQuickConnect(primaryDevice)
                        : widget.onAddComputer,
                    child: Text(primaryDevice != null ? 'Connect' : 'Pair'),
                  ),
              ],
            ),
          ),
        ),

        if (widget.prefs.showQuickActions && shortcuts.isNotEmpty) ...[
          const SizedBox(height: 18),
          Text(
            'SHORTCUTS',
            style: Theme.of(context).textTheme.labelMedium?.copyWith(
                  color: MhTheme.mutedGrey,
                  letterSpacing: 1.1,
                  fontWeight: FontWeight.w700,
                ),
          ),
          const SizedBox(height: 10),
          GridView.count(
            crossAxisCount: 2,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            mainAxisSpacing: 10,
            crossAxisSpacing: 10,
            childAspectRatio: 1.75,
            children: shortcuts
                .map((s) => _QuickTile(
                      icon: s.icon,
                      label: s.label,
                      onTap: s.onTap,
                    ))
                .toList(),
          ),
        ],

        if (widget.prefs.showRecentComputers) ...[
          const SizedBox(height: 18),
          Text(
            'RECENT COMPUTERS (${filteredDevices.length})',
            style: Theme.of(context).textTheme.labelMedium?.copyWith(
                  color: MhTheme.mutedGrey,
                  letterSpacing: 1.1,
                  fontWeight: FontWeight.w700,
                ),
          ),
          const SizedBox(height: 10),
          if (filteredDevices.isEmpty)
            MhSurfaceCard(
              onTap: widget.onAddComputer,
              child: const Row(
                children: [
                  Icon(Icons.add_circle_outline, color: MhTheme.mutedGrey),
                  SizedBox(width: 12),
                  Expanded(child: Text('Add your Windows PC via QR Code')),
                ],
              ),
            )
          else
            ...filteredDevices.take(3).map((d) {
              final online =
                  isConnected && widget.activeDevice?.hostId == d.hostId;
              return Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: MhSurfaceCard(
                  onTap: () => widget.onQuickConnect(d),
                  padding:
                      const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                  child: Row(
                    children: [
                      Container(
                        width: 10,
                        height: 10,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: online
                              ? const Color(0xFF22C55E)
                              : MhTheme.mutedGrey,
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              d.hostName,
                              style:
                                  const TextStyle(fontWeight: FontWeight.w700),
                            ),
                            Text(
                              online ? 'Online • Connected' : 'Offline / Ready',
                              style: const TextStyle(
                                fontSize: 12,
                                color: MhTheme.mutedGrey,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const Icon(Icons.chevron_right_rounded,
                          color: MhTheme.mutedGrey),
                    ],
                  ),
                ),
              );
            }),
        ],
      ],
    );
  }
}

class _ShortcutDef {
  final String label;
  final IconData icon;
  final VoidCallback onTap;
  final bool visible;

  _ShortcutDef(this.label, this.icon, this.onTap, this.visible);
}

class _QuickTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  const _QuickTile({
    required this.icon,
    required this.label,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return MhSurfaceCard(
      onTap: onTap,
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Icon(icon, size: 24, color: Colors.white),
          Text(
            label,
            style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
          ),
        ],
      ),
    );
  }
}
