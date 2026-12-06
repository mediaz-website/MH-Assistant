import 'dart:async';
import 'package:app_links/app_links.dart';
import 'package:material_ui/material_ui.dart';
import 'models/device.dart';
import 'screens/connect_screen.dart';
import 'screens/pairing_screen.dart';
import 'screens/remote_desktop_screen.dart';
import 'screens/settings_screen.dart';
import 'screens/task_center_screen.dart';
import 'screens/voice_screen.dart';
import 'services/relay_client.dart';
import 'services/secure_store.dart';
import 'services/wake_service.dart';
import 'theme/mh_theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(MhComputerAssistantApp(tokenStore: SecureTokenStore()));
}

class MhComputerAssistantApp extends StatefulWidget {
  final TokenStore tokenStore;

  const MhComputerAssistantApp({super.key, required this.tokenStore});

  @override
  State<MhComputerAssistantApp> createState() => _MhComputerAssistantAppState();
}

class _MhComputerAssistantAppState extends State<MhComputerAssistantApp>
    with WidgetsBindingObserver {
  final RelayClient _relay = RelayClient();
  List<PairedDevice> _devices = [];
  final List<TaskItem> _tasks = [];
  RelayConnectionState _connState = RelayConnectionState.disconnected;
  FramePacket? _latestFrame;

  int _tabIndex = 0;
  bool _darkMode = true;
  bool _largeTargets = false;
  double _textScale = 1.0;

  StreamSubscription? _stateSub;
  StreamSubscription? _frameSub;
  StreamSubscription? _errSub;
  StreamSubscription? _taskSub;
  StreamSubscription<Uri>? _linkSub;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _loadDevices();
    _initDeepLinks();
    _stateSub = _relay.stateStream.listen((s) {
      if (mounted) setState(() => _connState = s);
    });
    _frameSub = _relay.frameStream.listen((f) {
      if (mounted) setState(() => _latestFrame = f);
    });
    _errSub = _relay.errorStream.listen((msg) {
      if (!mounted) return;
      ScaffoldMessenger.maybeOf(context)
          ?.showSnackBar(SnackBar(content: Text(msg)));
    });
    _taskSub = _relay.taskStream.listen(_handleTaskUpdate);
  }

  void _handleTaskUpdate(Map<String, dynamic> data) {
    final taskId = (data['task_id'] as String?) ?? 'task';
    final state = (data['state'] as String?) ?? 'executing';
    final msg = (data['message'] as String?) ?? '';
    final title = (data['title'] as String?) ?? taskId;
    final waiting = state == 'waiting_for_approval';
    final stepId = data['step_id'] as String?;
    if (!mounted) return;
    setState(() {
      final idx = _tasks.indexWhere((t) => t.taskId == taskId);
      final updated = TaskItem(
        taskId: taskId,
        title: title,
        state: state,
        detail: msg,
        waitingApproval: waiting,
        pendingStepId: stepId,
        updatedAt: DateTime.now(),
      );
      if (idx >= 0) {
        _tasks[idx] = updated;
      } else {
        _tasks.insert(0, updated);
      }
    });
  }

  Future<void> _initDeepLinks() async {
    try {
      final appLinks = AppLinks();
      final initial = await appLinks.getInitialLink();
      if (initial != null) await _handlePairUri(initial);
      _linkSub = appLinks.uriLinkStream.listen(_handlePairUri);
    } catch (_) {
      // Ignored in widget tests without platform channels
    }
  }

  Future<void> _handlePairUri(Uri uri) async {
    final payload = PairingPayload.tryParsePairLink(uri.toString());
    if (payload == null) return;
    final dev = PairedDevice(
      hostId: payload.hostId,
      hostName: payload.hostName,
      relayUrl: payload.relayUrl,
      deviceId:
          'android-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}',
      token: 'paired-${payload.pairingCode.toUpperCase()}',
      pairedAt: DateTime.now().toUtc(),
    );
    await _addPairedDevice(dev);
    await _relay.connect(dev);
    _refreshPowerProfile(dev);
    if (mounted) setState(() => _tabIndex = 1);
  }

  Future<void> _refreshPowerProfile(PairedDevice dev) async {
    final profile = await WakeService.fetchPowerProfile(dev);
    if (profile == null) return;
    final updated = dev.copyWith(
      macAddress: (profile['mac_address'] as String?) ?? dev.macAddress,
      wolCapability:
          (profile['wol_capability'] as String?) ?? dev.wolCapability,
      lastSeen: DateTime.now().toUtc(),
    );
    await _addPairedDevice(updated);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.inactive) {
      _relay.sendLifecyclePaused(true);
    } else if (state == AppLifecycleState.resumed) {
      _relay.sendLifecyclePaused(false);
    }
  }

  Future<void> _loadDevices() async {
    final loaded = await widget.tokenStore.loadDevices();
    if (mounted) setState(() => _devices = loaded);
  }

  Future<void> _addPairedDevice(PairedDevice device) async {
    final updated = [
      device,
      ..._devices.where((d) => d.hostId != device.hostId),
    ];
    await widget.tokenStore.saveDevices(updated);
    if (mounted) setState(() => _devices = updated);
  }

  Future<void> _revokeDevice(PairedDevice device) async {
    if (_relay.activeDevice?.hostId == device.hostId) {
      await _relay.disconnect();
    }
    final updated = _devices.where((d) => d.hostId != device.hostId).toList();
    await widget.tokenStore.saveDevices(updated);
    if (mounted) setState(() => _devices = updated);
  }

  Future<void> _signOutAll() async {
    await _relay.disconnect();
    await widget.tokenStore.clearAll();
    if (mounted) {
      setState(() {
        _devices = [];
        _latestFrame = null;
      });
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _stateSub?.cancel();
    _frameSub?.cancel();
    _errSub?.cancel();
    _taskSub?.cancel();
    _linkSub?.cancel();
    _relay.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'MH Computer Assistant',
      debugShowCheckedModeBanner: false,
      theme: MhTheme.light(),
      darkTheme: MhTheme.dark(),
      themeMode: _darkMode ? ThemeMode.dark : ThemeMode.light,
      builder: (context, child) {
        final mq = MediaQuery.of(context);
        return MediaQuery(
          data: mq.copyWith(textScaler: TextScaler.linear(_textScale)),
          child: child ?? const SizedBox.shrink(),
        );
      },
      home: Builder(
        builder: (navContext) {
          final isRemoteLandscape = _tabIndex == 1 &&
              MediaQuery.of(navContext).orientation == Orientation.landscape;
          return Scaffold(
            appBar: isRemoteLandscape
                ? null
                : AppBar(
                    title: Text(
                      [
                        'Connect',
                        'Remote Desktop',
                        'Voice Assistant',
                        'Task Center',
                        'Security & Settings',
                      ][_tabIndex],
                    ),
                  ),
          body: IndexedStack(
            index: _tabIndex,
            children: [
              ConnectScreen(
                devices: _devices,
                activeDevice: _relay.activeDevice,
                connectionState: _connState,
                largeTargets: _largeTargets,
                onOpenPairing: () {
                  Navigator.of(navContext).push(
                    MaterialPageRoute(
                      builder: (_) => PairingScreen(onPaired: _addPairedDevice),
                    ),
                  );
                },
                onConnect: (dev) async {
                  await _relay.connect(dev);
                  if (mounted) setState(() => _tabIndex = 1);
                },
                onDisconnect: () => _relay.disconnect(),
                onLockSession: () => _relay.sendInput(
                  const RemoteInputEvent(eventType: 'lock_session'),
                ),
                onRevokeDevice: _revokeDevice,
                onUpdateDevice: _addPairedDevice,
              ),
              RemoteDesktopScreen(
                activeDevice: _relay.activeDevice,
                connectionState: _connState,
                latestFrame: _latestFrame,
                onSendInput: _relay.sendInput,
                onChangeQuality: _relay.sendQualityPreset,
                onVoiceCommand: _relay.sendVoiceCommand,
                onDisconnect: () => _relay.disconnect(),
              ),
              VoiceScreen(
                isConnected: _connState == RelayConnectionState.connected,
                spokenResponseStream: _relay.voiceResponseStream,
                onSubmitCommand: (text) {
                  _handleTaskUpdate({
                    'task_id': 'cmd-${DateTime.now().millisecondsSinceEpoch}',
                    'title': text,
                    'state': _connState == RelayConnectionState.connected
                        ? 'understanding'
                        : 'queued',
                    'message': _connState == RelayConnectionState.connected
                        ? 'Sent to Windows agent'
                        : 'Waiting for connection',
                  });
                  _relay.sendVoiceCommand(text);
                },
                onCancelCommand: _relay.sendCancelCommand,
              ),
              TaskCenterScreen(
                tasks: _tasks,
                onApproval: _relay.sendTaskApproval,
                onCancelTask: (_) => _relay.sendCancelCommand(),
              ),
              SettingsScreen(
                devices: _devices,
                darkMode: _darkMode,
                largeTargets: _largeTargets,
                textScale: _textScale,
                suggestedUpdateUrl: _relay.latestHostLanUrl,
                onToggleDarkMode: (v) => setState(() => _darkMode = v),
                onToggleLargeTargets: (v) => setState(() => _largeTargets = v),
                onChangeTextScale: (v) => setState(() => _textScale = v),
                onRevokeDevice: _revokeDevice,
                onSignOutAll: _signOutAll,
              ),
            ],
          ),
          bottomNavigationBar: isRemoteLandscape
              ? null
              : NavigationBar(
                  selectedIndex: _tabIndex,
            onDestinationSelected: (idx) {
              setState(() => _tabIndex = idx);
              if (idx == 1) {
                _relay.sendLifecyclePaused(false);
              }
            },
            destinations: const [
              NavigationDestination(
                icon: Icon(Icons.devices_outlined),
                selectedIcon: Icon(Icons.devices),
                label: 'Connect',
              ),
              NavigationDestination(
                icon: Icon(Icons.desktop_windows_outlined),
                selectedIcon: Icon(Icons.desktop_windows),
                label: 'Remote',
              ),
              NavigationDestination(
                icon: Icon(Icons.mic_none),
                selectedIcon: Icon(Icons.mic),
                label: 'Voice',
              ),
              NavigationDestination(
                icon: Icon(Icons.checklist_rtl),
                selectedIcon: Icon(Icons.checklist),
                label: 'Tasks',
              ),
              NavigationDestination(
                icon: Icon(Icons.security_outlined),
                selectedIcon: Icon(Icons.security),
                label: 'Settings',
              ),
            ],
          ),
        );
      },
    ),
    );
  }
}
