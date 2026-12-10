import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import '../models/device.dart';
import '../services/mobile_host_service.dart';
import '../services/relay_client.dart';
import '../services/wake_service.dart';
import '../theme/mh_theme.dart';

class ConnectScreen extends StatefulWidget {
  final List<PairedDevice> devices;
  final PairedDevice? activeDevice;
  final RelayConnectionState connectionState;
  final bool largeTargets;
  final VoidCallback onOpenPairing;
  final ValueChanged<PairedDevice> onConnect;
  final VoidCallback onDisconnect;
  final VoidCallback onLockSession;
  final ValueChanged<PairedDevice> onRevokeDevice;
  final ValueChanged<PairedDevice>? onUpdateDevice;
  final ValueChanged<PairedDevice>? onOpenApps;
  final Future<void> Function(PairedDevice)? onPowerOn;
  final MobileHostService? mobileHost;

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
    this.onUpdateDevice,
    this.onOpenApps,
    this.onPowerOn,
    this.mobileHost,
  });

  @override
  State<ConnectScreen> createState() => _ConnectScreenState();
}

class _ConnectScreenState extends State<ConnectScreen> {
  final Map<String, WakeProgress> _wakeStates = {};
  final Set<String> _wakingHosts = {};

  Future<void> _handlePowerOn(
    PairedDevice dev, {
    required bool useFingerbot,
  }) async {
    if (_wakingHosts.contains(dev.hostId)) return;
    if (widget.onPowerOn != null) {
      await widget.onPowerOn!(dev);
      return;
    }
    setState(() {
      _wakingHosts.add(dev.hostId);
      _wakeStates[dev.hostId] = WakeProgress(
        status: 'sending_magic_packet',
        message: useFingerbot
            ? 'Triggering Fingerbot...'
            : 'Sending AC / WoL power-on...',
      );
    });
    final stream = useFingerbot
        ? WakeService.powerOnFingerbot(dev)
        : WakeService.powerOnAcWol(dev);
    await for (final progress in stream) {
      if (!mounted) return;
      setState(() {
        _wakeStates[dev.hostId] = progress;
      });
      if (progress.status == 'connected') {
        widget.onConnect(dev);
      }
    }
    if (mounted) {
      setState(() => _wakingHosts.remove(dev.hostId));
    }
  }

  String _formatWolLabel(PairedDevice dev) {
    if (dev.triggerType == 'switchbot') {
      return 'Power ON: SwitchBot Fingerbot';
    }
    if (dev.triggerType == 'webhook') {
      return 'Power ON: Fingerbot Webhook';
    }
    switch (dev.wolCapability) {
      case 'supported':
        return 'WoL: Supported';
      case 'sleep_only':
        return 'WoL: Sleep-only';
      default:
        return 'WoL: Not supported';
    }
  }

  Future<void> _renameDeviceDialog(PairedDevice dev) async {
    final ctrl = TextEditingController(text: dev.hostName);
    final newName = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Rename Computer'),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'Computer Name'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(ctrl.text.trim()),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (newName != null && newName.isNotEmpty) {
      widget.onUpdateDevice?.call(dev.copyWith(hostName: newName));
    }
  }

  Future<void> _openPowerSetupDialog(PairedDevice dev) async {
    final macCtrl = TextEditingController(text: dev.macAddress);
    final acUrlCtrl = TextEditingController(text: dev.acWebhookUrl);
    final tokenCtrl = TextEditingController(text: dev.switchbotToken);
    final secretCtrl = TextEditingController(text: dev.switchbotSecret);
    final devIdCtrl = TextEditingController(text: dev.switchbotDeviceId);
    final urlCtrl = TextEditingController(text: dev.webhookUrl);
    final bearerCtrl = TextEditingController(text: dev.webhookBearerToken);

    final updated = await showDialog<PairedDevice>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Power ON Setup • ${dev.hostName}'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                '1. AC Power / Smart Plug / WoL',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 6),
              TextField(
                controller: macCtrl,
                decoration: const InputDecoration(
                  labelText: 'PC MAC Address (for WoL)',
                  hintText: 'AA:BB:CC:DD:EE:FF',
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: acUrlCtrl,
                decoration: const InputDecoration(
                  labelText: 'AC Smart Plug Webhook URL (Optional)',
                  hintText: 'https://... (leave empty for WoL)',
                ),
              ),
              const SizedBox(height: 14),
              const Text(
                '2. Fingerbot (SwitchBot / Webhook)',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 6),
              TextField(
                controller: tokenCtrl,
                decoration: const InputDecoration(
                  labelText: 'SwitchBot Open Token',
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: secretCtrl,
                obscureText: true,
                decoration: const InputDecoration(
                  labelText: 'SwitchBot Secret Key',
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: devIdCtrl,
                decoration: const InputDecoration(
                  labelText: 'SwitchBot Device ID',
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: urlCtrl,
                decoration: const InputDecoration(
                  labelText: 'Or Fingerbot Webhook POST URL',
                  hintText: 'https://...',
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: bearerCtrl,
                obscureText: true,
                decoration: const InputDecoration(
                  labelText: 'Webhook Bearer Token (Optional)',
                ),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () {
              Navigator.of(ctx).pop(
                dev.copyWith(
                  macAddress: macCtrl.text.trim().toUpperCase(),
                  acWebhookUrl: acUrlCtrl.text.trim(),
                  switchbotToken: tokenCtrl.text.trim(),
                  switchbotSecret: secretCtrl.text.trim(),
                  switchbotDeviceId: devIdCtrl.text.trim(),
                  webhookUrl: urlCtrl.text.trim(),
                  webhookBearerToken: bearerCtrl.text.trim(),
                ),
              );
            },
            child: const Text('Save'),
          ),
        ],
      ),
    );

    macCtrl.dispose();
    acUrlCtrl.dispose();
    tokenCtrl.dispose();
    secretCtrl.dispose();
    devIdCtrl.dispose();
    urlCtrl.dispose();
    bearerCtrl.dispose();

    if (updated != null) {
      widget.onUpdateDevice?.call(updated);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Power ON setup saved!'),
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final minHeight = widget.largeTargets ? 56.0 : 46.0;
    final devices = widget.devices;
    final activeDevice = widget.activeDevice;
    final connectionState = widget.connectionState;
    final onOpenPairing = widget.onOpenPairing;
    final onConnect = widget.onConnect;
    final onDisconnect = widget.onDisconnect;
    final onLockSession = widget.onLockSession;
    final onRevokeDevice = widget.onRevokeDevice;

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
                      'MH Assistant',
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      activeDevice != null &&
                              connectionState == RelayConnectionState.connected
                          ? 'Connected to ${activeDevice.hostName}'
                          : 'Intelligent Remote Control',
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
                              const SizedBox(height: 2),
                              Text(
                                '${_formatWolLabel(dev)}${dev.macAddress.isNotEmpty ? " • ${dev.macAddress}" : ""}',
                                style: Theme.of(context)
                                    .textTheme
                                    .bodySmall
                                    ?.copyWith(
                                      color: MhTheme.mutedGrey,
                                      fontSize: 11,
                                    ),
                              ),
                            ],
                          ),
                        ),
                        IconButton(
                          tooltip: 'Rename computer',
                          visualDensity: VisualDensity.compact,
                          onPressed: () => _renameDeviceDialog(dev),
                          icon: const Icon(Icons.edit_outlined,
                              size: 20, color: MhTheme.mutedGrey),
                        ),
                        IconButton(
                          tooltip: 'Power ON Setup',
                          visualDensity: VisualDensity.compact,
                          onPressed: () => _openPowerSetupDialog(dev),
                          icon: const Icon(Icons.bolt_outlined,
                              size: 20, color: MhTheme.mutedGrey),
                        ),
                        IconButton(
                          tooltip: 'Revoke device',
                          visualDensity: VisualDensity.compact,
                          onPressed: () => onRevokeDevice(dev),
                          icon: const Icon(Icons.delete_outline,
                              size: 20, color: MhTheme.mutedGrey),
                        ),
                      ],
                    ),
                    if (_wakeStates[dev.hostId] != null) ...[
                      const SizedBox(height: 10),
                      Container(
                        width: double.infinity,
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 8),
                        decoration: BoxDecoration(
                          color: _wakeStates[dev.hostId]!.isError
                              ? Colors.redAccent.withValues(alpha: 0.14)
                              : Colors.white.withValues(alpha: 0.08),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: Text(
                          _wakeStates[dev.hostId]!.message,
                          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                color: _wakeStates[dev.hostId]!.isError
                                    ? Colors.redAccent.shade100
                                    : Colors.white,
                              ),
                        ),
                      ),
                    ],
                    const SizedBox(height: 14),
                    if (!isConnected) ...[
                      Row(
                        children: [
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: _wakingHosts.contains(dev.hostId)
                                  ? null
                                  : () => _handlePowerOn(dev, useFingerbot: true),
                              style: OutlinedButton.styleFrom(
                                minimumSize: Size(0, minHeight),
                              ),
                              icon: Icon(_wakingHosts.contains(dev.hostId)
                                  ? Icons.hourglass_top
                                  : Icons.touch_app_outlined),
                              label: const Text('Fingerbot ON'),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: _wakingHosts.contains(dev.hostId)
                                  ? null
                                  : () =>
                                      _handlePowerOn(dev, useFingerbot: false),
                              style: OutlinedButton.styleFrom(
                                minimumSize: Size(0, minHeight),
                              ),
                              icon: Icon(_wakingHosts.contains(dev.hostId)
                                  ? Icons.hourglass_top
                                  : Icons.power_settings_new_rounded),
                              label: const Text('AC / WoL ON'),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 10),
                    ],
                    Row(
                      children: [
                        Expanded(
                          child: isConnected
                              ? Row(
                                  children: [
                                    Expanded(
                                      child: OutlinedButton.icon(
                                        onPressed: onDisconnect,
                                        style: OutlinedButton.styleFrom(
                                          minimumSize: Size(0, minHeight),
                                        ),
                                        icon: const Icon(Icons.link_off),
                                        label: const Text('Unpair'),
                                      ),
                                    ),
                                    if (widget.onOpenApps != null) ...[
                                      const SizedBox(width: 8),
                                      FilledButton.tonalIcon(
                                        onPressed: () =>
                                            widget.onOpenApps!(dev),
                                        style: FilledButton.styleFrom(
                                          minimumSize: Size(0, minHeight),
                                        ),
                                        icon: const Icon(Icons.apps_rounded),
                                        label: const Text('Apps'),
                                      ),
                                    ],
                                    const SizedBox(width: 8),
                                    IconButton.outlined(
                                      tooltip: 'Delete from History',
                                      onPressed: () => onRevokeDevice(dev),
                                      icon: const Icon(Icons.delete_outline, color: Colors.redAccent),
                                    ),
                                  ],
                                )
                              : Row(
                                  children: [
                                    Expanded(
                                      child: FilledButton.icon(
                                        onPressed: isConnecting
                                            ? null
                                            : () => onConnect(dev),
                                        style: FilledButton.styleFrom(
                                          minimumSize: Size(0, minHeight),
                                        ),
                                        icon: Icon(isConnecting
                                            ? Icons.hourglass_top
                                            : Icons.refresh_rounded),
                                        label: Text(
                                            isConnecting ? 'Connecting...' : 'Reconnect'),
                                      ),
                                    ),
                                    const SizedBox(width: 8),
                                    OutlinedButton(
                                      onPressed: () => onRevokeDevice(dev),
                                      style: OutlinedButton.styleFrom(
                                        minimumSize: Size(0, minHeight),
                                      ),
                                      child: const Text('Delete'),
                                    ),
                                  ],
                                ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            );
          }),
        if (widget.mobileHost != null) ...[
          const SizedBox(height: 16),
          AnimatedBuilder(
            animation: widget.mobileHost!,
            builder: (context, _) {
              final host = widget.mobileHost!;
              return Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          const Icon(Icons.smartphone, size: 20),
                          const SizedBox(width: 8),
                          const Expanded(
                            child: Text(
                              'Share This Phone (Mobile Host)',
                              style: TextStyle(fontWeight: FontWeight.w700),
                            ),
                          ),
                          Switch(
                            value: host.isRunning,
                            onChanged: (on) {
                              if (on) {
                                host.start(
                                  relayUrl: widget.activeDevice?.relayUrl,
                                );
                              } else {
                                host.stop();
                              }
                            },
                          ),
                        ],
                      ),
                      Text(
                        host.isRunning
                            ? 'Host ID: ${host.hostId}\nPairing Code: ${host.pairingCode} (Token: paired-${host.pairingCode})\nPeers: ${host.connectedPeerCount} • ${host.lastEvent}'
                            : 'Turn ON so another Mobile or PC can connect to this phone.',
                        style: const TextStyle(
                          fontSize: 12,
                          color: MhTheme.mutedGrey,
                        ),
                      ),
                      if (host.isRunning && host.pairLink.isNotEmpty) ...[
                        const SizedBox(height: 8),
                        OutlinedButton.icon(
                          onPressed: () {
                            Clipboard.setData(
                              ClipboardData(text: host.pairLink),
                            );
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                content: Text('Mobile Host pair link copied'),
                              ),
                            );
                          },
                          icon: const Icon(Icons.copy, size: 16),
                          label: const Text('Copy Pair Link'),
                        ),
                      ],
                    ],
                  ),
                ),
              );
            },
          ),
        ],
      ],
    );
  }
}
