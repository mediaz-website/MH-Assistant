import 'package:material_ui/material_ui.dart';
import '../models/device.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';

class HomeDashboardScreen extends StatelessWidget {
  final List<PairedDevice> devices;
  final PairedDevice? activeDevice;
  final RelayConnectionState connectionState;
  final ValueChanged<PairedDevice> onQuickConnect;
  final VoidCallback onDisconnect;
  final VoidCallback onOpenRemote;
  final VoidCallback onOpenVoice;
  final VoidCallback onOpenTextCommand;
  final VoidCallback onOpenWake;
  final VoidCallback onOpenSettings;
  final VoidCallback onAddComputer;

  const HomeDashboardScreen({
    super.key,
    required this.devices,
    required this.activeDevice,
    required this.connectionState,
    required this.onQuickConnect,
    required this.onDisconnect,
    required this.onOpenRemote,
    required this.onOpenVoice,
    required this.onOpenTextCommand,
    required this.onOpenWake,
    required this.onOpenSettings,
    required this.onAddComputer,
  });

  @override
  Widget build(BuildContext context) {
    final isConnected = connectionState == RelayConnectionState.connected;
    final primaryDevice =
        activeDevice ?? (devices.isNotEmpty ? devices.first : null);

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        // Header
        Row(
          children: [
            const MhLogoBadge(size: 44),
            const SizedBox(width: 12),
            const Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'MH Assistant',
                    style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
                  ),
                  Text(
                    'Intelligent Remote Control',
                    style: TextStyle(fontSize: 12, color: MhTheme.mutedGrey),
                  ),
                ],
              ),
            ),
            IconButton(
              tooltip: 'Settings',
              onPressed: onOpenSettings,
              icon: const Icon(Icons.tune_rounded),
            ),
          ],
        ),
        const SizedBox(height: 16),

        // Main 3D Connection Panel with animated ring
        Transform(
          alignment: Alignment.center,
          transform: Matrix4.identity()
            ..setEntry(3, 2, 0.001)
            ..rotateX(-0.02),
          child: MhSurfaceCard(
            child: Column(
              children: [
                AnimatedContainer(
                  duration: const Duration(milliseconds: 350),
                  width: 84,
                  height: 84,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: LinearGradient(
                      colors: isConnected
                          ? [
                              MhTheme.electricBlue.withValues(alpha: 0.35),
                              Colors.white.withValues(alpha: 0.12),
                            ]
                          : [
                              Colors.white.withValues(alpha: 0.08),
                              Colors.white.withValues(alpha: 0.02),
                            ],
                    ),
                    border: Border.all(
                      color: isConnected
                          ? MhTheme.electricBlue
                          : MhTheme.borderDark,
                      width: 2.2,
                    ),
                    boxShadow: isConnected
                        ? [
                            BoxShadow(
                              color:
                                  MhTheme.electricBlue.withValues(alpha: 0.35),
                              blurRadius: 24,
                            ),
                          ]
                        : null,
                  ),
                  child: Icon(
                    isConnected
                        ? Icons.desktop_windows_rounded
                        : Icons.devices_other_rounded,
                    size: 36,
                    color: Colors.white,
                  ),
                ),
                const SizedBox(height: 14),
                Text(
                  isConnected
                      ? 'Connected to ${activeDevice?.hostName ?? "PC"}'
                      : primaryDevice != null
                          ? 'Ready: ${primaryDevice.hostName}'
                          : 'No Computer Paired Yet',
                  style: const TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  isConnected
                      ? 'Encrypted Cloudflare Relay Active'
                      : primaryDevice != null
                          ? 'Tap Quick Connect to start remote session'
                          : 'Scan desktop QR code to add your first PC',
                  style: const TextStyle(
                    fontSize: 12,
                    color: MhTheme.mutedGrey,
                  ),
                ),
                const SizedBox(height: 16),
                SizedBox(
                  width: double.infinity,
                  child: isConnected
                      ? OutlinedButton.icon(
                          onPressed: onDisconnect,
                          icon: const Icon(Icons.link_off),
                          label: const Text('Disconnect'),
                        )
                      : FilledButton.icon(
                          onPressed: primaryDevice != null
                              ? () => onQuickConnect(primaryDevice)
                              : onAddComputer,
                          icon: Icon(primaryDevice != null
                              ? Icons.bolt_rounded
                              : Icons.qr_code_scanner_rounded),
                          label: Text(primaryDevice != null
                              ? 'Quick Connect'
                              : 'Add Computer'),
                        ),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 18),

        // Quick Actions Grid
        Text(
          'QUICK ACTIONS',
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
          childAspectRatio: 1.65,
          children: [
            _QuickTile(
              icon: Icons.desktop_windows_outlined,
              label: 'Remote Desktop',
              onTap: onOpenRemote,
            ),
            _QuickTile(
              icon: Icons.mic_none_rounded,
              label: 'Voice Control',
              onTap: onOpenVoice,
            ),
            _QuickTile(
              icon: Icons.terminal_rounded,
              label: 'Text Command',
              onTap: onOpenTextCommand,
            ),
            _QuickTile(
              icon: Icons.power_settings_new_rounded,
              label: 'Wake Computer',
              onTap: onOpenWake,
            ),
          ],
        ),
        const SizedBox(height: 18),

        // Recently Used Computers
        Text(
          'RECENT COMPUTERS (${devices.length})',
          style: Theme.of(context).textTheme.labelMedium?.copyWith(
                color: MhTheme.mutedGrey,
                letterSpacing: 1.1,
                fontWeight: FontWeight.w700,
              ),
        ),
        const SizedBox(height: 10),
        if (devices.isEmpty)
          MhSurfaceCard(
            onTap: onAddComputer,
            child: const Row(
              children: [
                Icon(Icons.add_circle_outline, color: MhTheme.mutedGrey),
                SizedBox(width: 12),
                Expanded(child: Text('Add your Windows PC via QR Code')),
              ],
            ),
          )
        else
          ...devices.take(3).map((d) {
            final online =
                isConnected && activeDevice?.hostId == d.hostId;
            return Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: MhSurfaceCard(
                onTap: () => onQuickConnect(d),
                padding: const EdgeInsets.symmetric(
                    horizontal: 14, vertical: 12),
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
                            style: const TextStyle(
                                fontWeight: FontWeight.w700),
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
    );
  }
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
