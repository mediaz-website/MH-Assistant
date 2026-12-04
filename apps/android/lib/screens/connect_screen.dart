import 'package:material_ui/material_ui.dart';
import '../models/device.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';

class ConnectScreen extends StatelessWidget {
  final List<PairedDevice> devices;
  final PairedDevice? activeDevice;
  final RelayConnectionState connectionState;
  final bool largeTargets;
  final VoidCallback onOpenPairing;
  final ValueChanged<PairedDevice> onConnect;
  final VoidCallback onDisconnect;
  final VoidCallback onLockSession;
  final ValueChanged<PairedDevice> onRevokeDevice;

  const ConnectScreen({
    super.key,
    required this.devices,
    required this.activeDevice,
    required this.connectionState,
    required this.largeTargets,
    required this.onOpenPairing,
    required this.onConnect,
    required this.onDisconnect,
    required this.onLockSession,
    required this.onRevokeDevice,
  });

  @override
  Widget build(BuildContext context) {
    final minHeight = largeTargets ? 56.0 : 46.0;

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        MhSurfaceCard(
          child: Row(
            children: [
              const MhLogoBadge(size: 48),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'MH Computer Assistant',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      activeDevice != null &&
                              connectionState == RelayConnectionState.connected
                          ? 'Connected to ${activeDevice!.hostName}'
                          : 'Mediazz Hub • Secure Remote Control',
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            color: MhTheme.mutedGrey,
                          ),
                    ),
                  ],
                ),
              ),
              FilledButton.icon(
                onPressed: onOpenPairing,
                style: FilledButton.styleFrom(
                  minimumSize: Size(0, minHeight),
                ),
                icon: const Icon(Icons.qr_code_scanner, size: 18),
                label: const Text('Pair PC'),
              ),
            ],
          ),
        ),
        const SizedBox(height: 20),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text(
              'PAIRED COMPUTERS (${devices.length})',
              style: Theme.of(context).textTheme.labelMedium?.copyWith(
                    letterSpacing: 1.2,
                    color: MhTheme.mutedGrey,
                    fontWeight: FontWeight.w700,
                  ),
            ),
            if (activeDevice != null &&
                connectionState == RelayConnectionState.connected)
              TextButton.icon(
                onPressed: onLockSession,
                icon: const Icon(Icons.lock_outline, size: 16),
                label: const Text('Lock PC'),
              ),
          ],
        ),
        const SizedBox(height: 10),
        if (devices.isEmpty)
          MhSurfaceCard(
            padding: const EdgeInsets.all(24),
            child: Column(
              children: [
                const Icon(Icons.desktop_windows_outlined,
                    size: 40, color: MhTheme.mutedGrey),
                const SizedBox(height: 12),
                Text(
                  'No Paired Computers Yet',
                  style: Theme.of(context).textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                ),
                const SizedBox(height: 6),
                const Text(
                  'Tap "Pair PC" and enter the one-time code or QR payload from your Windows MH Agent.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: MhTheme.mutedGrey),
                ),
                const SizedBox(height: 16),
                OutlinedButton.icon(
                  onPressed: onOpenPairing,
                  style: OutlinedButton.styleFrom(
                    minimumSize: Size(160, minHeight),
                  ),
                  icon: const Icon(Icons.add_link),
                  label: const Text('Pair Windows PC'),
                ),
              ],
            ),
          )
        else
          ...devices.map((dev) {
            final isActive = activeDevice?.hostId == dev.hostId;
            final isConnected =
                isActive && connectionState == RelayConnectionState.connected;
            final isConnecting =
                isActive && connectionState == RelayConnectionState.connecting;

            return Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: MhSurfaceCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Container(
                          width: 42,
                          height: 42,
                          decoration: BoxDecoration(
                            color: isConnected
                                ? Colors.white.withValues(alpha: 0.14)
                                : Colors.grey.withValues(alpha: 0.12),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Icon(
                            Icons.laptop_windows,
                            color: isConnected ? Colors.white : MhTheme.mutedGrey,
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                dev.hostName,
                                style: Theme.of(context)
                                    .textTheme
                                    .titleMedium
                                    ?.copyWith(fontWeight: FontWeight.w700),
                              ),
                              const SizedBox(height: 2),
                              Text(
                                '${dev.hostId} • ${isConnected ? "Connected" : isConnecting ? "Connecting..." : "Ready"}',
                                style: Theme.of(context)
                                    .textTheme
                                    .bodySmall
                                    ?.copyWith(color: MhTheme.mutedGrey),
                              ),
                            ],
                          ),
                        ),
                        IconButton(
                          tooltip: 'Revoke device',
                          onPressed: () => onRevokeDevice(dev),
                          icon: const Icon(Icons.delete_outline,
                              color: MhTheme.mutedGrey),
                        ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    Row(
                      children: [
                        Expanded(
                          child: isConnected
                              ? OutlinedButton.icon(
                                  onPressed: onDisconnect,
                                  style: OutlinedButton.styleFrom(
                                    minimumSize: Size(0, minHeight),
                                  ),
                                  icon: const Icon(Icons.link_off),
                                  label: const Text('Disconnect'),
                                )
                              : FilledButton.icon(
                                  onPressed: isConnecting
                                      ? null
                                      : () => onConnect(dev),
                                  style: FilledButton.styleFrom(
                                    minimumSize: Size(0, minHeight),
                                  ),
                                  icon: Icon(isConnecting
                                      ? Icons.hourglass_top
                                      : Icons.play_arrow_rounded),
                                  label: Text(
                                      isConnecting ? 'Connecting' : 'Connect'),
                                ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            );
          }),
      ],
    );
  }
}
