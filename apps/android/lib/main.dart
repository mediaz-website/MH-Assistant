import 'dart:async';
import 'package:app_links/app_links.dart';
import 'package:material_ui/material_ui.dart';
import 'models/app_preferences.dart';
import 'models/device.dart';
import 'screens/connect_screen.dart';
import 'screens/home_dashboard_screen.dart';
import 'screens/installed_apps_screen.dart';
import 'screens/pairing_screen.dart';
import 'screens/remote_desktop_screen.dart';
import 'screens/settings_screen.dart';
import 'screens/smartwatch_manager_screen.dart';
import 'screens/splash_screen.dart';
import 'screens/task_center_screen.dart';
import 'screens/voice_screen.dart';
import 'services/mobile_host_service.dart';
import 'services/relay_client.dart';
import 'services/secure_store.dart';
import 'services/smartwatch_manager.dart';
import 'services/update_service.dart';
import 'services/wake_service.dart';
import 'theme/mh_theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(MhComputerAssistantApp(tokenStore: SecureTokenStore()));
}

class MhComputerAssistantApp extends StatefulWidget {
  final TokenStore tokenStore;
  final bool showSplash;

  const MhComputerAssistantApp({
    super.key,
    required this.tokenStore,
    this.showSplash = true,
  });

  @override
  State<MhComputerAssistantApp> createState() => _MhComputerAssistantAppState();
}

class _MhComputerAssistantAppState extends State<MhComputerAssistantApp>
    with WidgetsBindingObserver {
  final RelayClient _relay = RelayClient();
  final MobileHostService _mobileHost = MobileHostService();
  final SmartwatchManager _watchManager = SmartwatchManager();
  List<PairedDevice> _devices = [];
  final List<TaskItem> _tasks = [];
  RelayConnectionState _connState = RelayConnectionState.disconnected;
  FramePacket? _latestFrame;

  int _tabIndex = 0;
  bool _splashDone = false;
  AppPreferences _prefs = const AppPreferences();
  bool get _darkMode => _prefs.darkMode;
  bool get _largeTargets => _prefs.largeTargets;
  double get _textScale => _prefs.textScale;

  StreamSubscription? _stateSub;
  StreamSubscription? _frameSub;
  StreamSubscription? _errSub;
  StreamSubscription? _taskSub;
  StreamSubscription? _watchSub;
  StreamSubscription? _watchVoiceSub;
  StreamSubscription<Uri>? _linkSub;

  @override
  void initState() {
    super.initState();
    _splashDone = !widget.showSplash;
    WidgetsBinding.instance.addObserver(this);
    _loadDevices();
    _initDeepLinks();
    _watchManager.startListeningEvents();
    _watchSub = _watchManager.watchActionStream.listen((action) {
      if (!mounted) return;
      if (action == 'start_voice') {
        setState(() => _tabIndex = 3);
        _watchManager.postWatchControls(isRecording: true);
      } else if (action == 'stop_voice' || action == 'emergency_stop') {
        _relay.sendVoiceInterrupt();
        _relay.sendCancelCommand();
        _watchManager.postWatchControls(isRecording: false);
      }
    });
    _watchVoiceSub = _relay.voiceResponseStream.listen((reply) {
      if (reply.text.isNotEmpty) {
        _watchManager.postAiReplyToWatch(
          _relay.activeDevice?.hostName ?? 'MH Assistant',
          reply.text,
        );
        _watchManager.postWatchControls(isRecording: false);
      }
    });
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
    if (taskId == 'mobile-remote-update') {
      final apkUrl = (data['apk_url'] as String?) ?? '';
      if (mounted) {
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(
          const SnackBar(content: Text('Admin initiated update — downloading latest APK...')),
        );
      }
      AppUpdateService.downloadAndInstallUpdate(
        apkUrl.isNotEmpty ? apkUrl : null,
        fallbackUrl: _relay.latestHostLanUrl,
      ).catchError((_) => '');
      return;
    }
    if (taskId == 'host-power-profile') {
      final active = _relay.activeDevice;
      if (active != null) {
        final mac = (data['mac_address'] as String?) ?? '';
        final wol = (data['wol_capability'] as String?) ?? '';
        final idx = _devices.indexWhere((d) => d.hostId == active.hostId);
        final base = idx >= 0 ? _devices[idx] : active;
        final updated = base.copyWith(
          macAddress: mac.isNotEmpty ? mac : base.macAddress,
          wolCapability: wol.isNotEmpty ? wol : base.wolCapability,
          lastSeen: DateTime.now().toUtc(),
        );
        _addPairedDevice(updated);
      }
      return;
    }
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
      if (widget.showSplash &&
          _connState == RelayConnectionState.disconnected &&
          _devices.isNotEmpty) {
        _relay.connect(_relay.activeDevice ?? _devices.first);
      }
    }
  }

  Future<void> _loadDevices() async {
    final loaded = await widget.tokenStore.loadDevices();
    if (mounted) setState(() => _devices = loaded);
    if (widget.showSplash &&
        loaded.isNotEmpty &&
        _connState == RelayConnectionState.disconnected) {
      unawaited(_relay.connect(loaded.first));
    }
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
    _watchSub?.cancel();
    _watchVoiceSub?.cancel();
    _linkSub?.cancel();
    _watchManager.dispose();
    _mobileHost.dispose();
    _relay.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'MH Assistant',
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
      home: !_splashDone
          ? MhSplashScreen(
              onFinished: () {
                if (mounted) setState(() => _splashDone = true);
              },
            )
          : Builder(
              builder: (navContext) {
                final isRemoteLandscape = _tabIndex == 2 &&
                    MediaQuery.of(navContext).orientation ==
                        Orientation.landscape;
                return Scaffold(
                  appBar: isRemoteLandscape
                      ? null
                      : AppBar(
                          title: Text(
                            const [
                              'MH Assistant',
                              'Devices',
                              'Remote Desktop',
                              'Assistant',
                              'Settings',
                            ][_tabIndex],
                          ),
                          actions: [
                            if (_tabIndex == 3 && _prefs.showTaskCenterShortcut)
                              IconButton(
                                tooltip: 'Task Center',
                                onPressed: () {
                                  Navigator.of(navContext).push(
                                    MaterialPageRoute(
                                      builder: (_) => Scaffold(
                                        appBar: AppBar(
                                          title: const Text('Task Center'),
                                        ),
                                        body: TaskCenterScreen(
                                          tasks: _tasks,
                                          onApproval: _relay.sendTaskApproval,
                                          onCancelTask: (_) =>
                                              _relay.sendCancelCommand(),
                                        ),
                                      ),
                                    ),
                                  );
                                },
                                icon: const Icon(Icons.checklist_rtl),
                              ),
                            Builder(
                              builder: (menuCtx) => IconButton(
                                tooltip: 'Menu',
                                onPressed: () =>
                                    Scaffold.of(menuCtx).openEndDrawer(),
                                icon: const Icon(Icons.menu_rounded),
                              ),
                            ),
                          ],
                        ),
                  endDrawer: isRemoteLandscape
                      ? null
                      : Drawer(
                          backgroundColor: MhTheme.charcoalSurface,
                          child: SafeArea(
                            child: ListView(
                              padding: const EdgeInsets.symmetric(vertical: 12),
                              children: [
                                const ListTile(
                                  leading: MhLogoBadge(size: 40),
                                  title: Text(
                                    'MH Assistant',
                                    style:
                                        TextStyle(fontWeight: FontWeight.w800),
                                  ),
                                  subtitle: Text('All Features & Settings'),
                                ),
                                const Divider(),
                                ListTile(
                                  leading: const Icon(Icons.home_outlined),
                                  title: const Text('Dashboard'),
                                  onTap: () {
                                    Navigator.pop(navContext);
                                    setState(() => _tabIndex = 0);
                                  },
                                ),
                                ListTile(
                                  leading: const Icon(Icons.devices_outlined),
                                  title: const Text('Devices & Power ON'),
                                  onTap: () {
                                    Navigator.pop(navContext);
                                    setState(() => _tabIndex = 1);
                                  },
                                ),
                                ListTile(
                                  leading: const Icon(
                                      Icons.desktop_windows_outlined),
                                  title: const Text('Remote Desktop'),
                                  onTap: () {
                                    Navigator.pop(navContext);
                                    setState(() => _tabIndex = 2);
                                  },
                                ),
                                ListTile(
                                  leading:
                                      const Icon(Icons.auto_awesome_outlined),
                                  title: const Text('Voice & Text Assistant'),
                                  onTap: () {
                                    Navigator.pop(navContext);
                                    setState(() => _tabIndex = 3);
                                  },
                                ),
                                if (_prefs.showInstalledAppsShortcut)
                                  ListTile(
                                    leading: const Icon(Icons.apps_rounded),
                                    title: const Text('Installed Apps'),
                                    onTap: () {
                                      Navigator.pop(navContext);
                                      final dev = _relay.activeDevice ??
                                          (_devices.isNotEmpty
                                              ? _devices.first
                                              : null);
                                      if (dev == null) {
                                        setState(() => _tabIndex = 1);
                                        return;
                                      }
                                      Navigator.of(navContext).push(
                                        MaterialPageRoute(
                                          builder: (_) => InstalledAppsScreen(
                                            hostName: dev.hostName,
                                            isConnected: _connState ==
                                                    RelayConnectionState
                                                        .connected &&
                                                _relay.activeDevice?.hostId ==
                                                    dev.hostId,
                                            appsStream: _relay.appsStream,
                                            onRefreshApps: (r) => _relay
                                                .requestInstalledApps(
                                                    refresh: r),
                                            onLaunchApp:
                                                _relay.launchInstalledApp,
                                          ),
                                        ),
                                      );
                                    },
                                  ),
                                if (_prefs.showTaskCenterShortcut)
                                  ListTile(
                                    leading: const Icon(Icons.checklist_rtl),
                                    title: const Text('Task Center'),
                                    onTap: () {
                                      Navigator.pop(navContext);
                                      Navigator.of(navContext).push(
                                        MaterialPageRoute(
                                          builder: (_) => Scaffold(
                                            appBar: AppBar(
                                              title: const Text('Task Center'),
                                            ),
                                            body: TaskCenterScreen(
                                              tasks: _tasks,
                                              onApproval:
                                                  _relay.sendTaskApproval,
                                              onCancelTask: (_) =>
                                                  _relay.sendCancelCommand(),
                                            ),
                                          ),
                                        ),
                                      );
                                    },
                                  ),
                                  ListTile(
                                    leading: const Icon(Icons.watch_outlined),
                                    title: const Text('Smartwatch & Device Manager'),
                                    subtitle: const Text('Universal Wear OS, BLE & Watch Bridge'),
                                    onTap: () {
                                      Navigator.pop(navContext);
                                      Navigator.of(navContext).push(
                                        MaterialPageRoute(
                                          builder: (_) => SmartwatchManagerScreen(
                                            manager: _watchManager,
                                            onStartVoice: () {
                                              Navigator.pop(navContext);
                                              setState(() => _tabIndex = 3);
                                            },
                                            onStopVoice: () => _relay.sendVoiceInterrupt(),
                                            onEmergencyStop: () => _relay.sendCancelCommand(),
                                          ),
                                        ),
                                      );
                                    },
                                  ),
                                const Divider(),
                                ListTile(
                                  leading: const Icon(Icons.tune_rounded),
                                  title: const Text(
                                      'Feature & Display Settings'),
                                  subtitle: const Text(
                                      'Voice, Font, Cursor, Language, Power'),
                                  onTap: () {
                                    Navigator.pop(navContext);
                                    setState(() => _tabIndex = 4);
                                  },
                                ),
                              ],
                            ),
                          ),
                        ),
                  body: IndexedStack(
                    index: _tabIndex,
                    children: [
                      HomeDashboardScreen(
                        devices: _devices,
                        activeDevice: _relay.activeDevice,
                        connectionState: _connState,
                        prefs: _prefs,
                        onQuickConnect: (dev) async {
                          await _relay.connect(dev);
                          if (mounted) setState(() => _tabIndex = 2);
                        },
                        onDisconnect: () => _relay.disconnect(),
                        onOpenRemote: () => setState(() => _tabIndex = 2),
                        onOpenVoice: () => setState(() => _tabIndex = 3),
                        onOpenTextCommand: () => setState(() => _tabIndex = 3),
                        onOpenWake: () => setState(() => _tabIndex = 1),
                        onOpenApps: () {
                          final dev = _relay.activeDevice ??
                              (_devices.isNotEmpty ? _devices.first : null);
                          if (dev == null) {
                            setState(() => _tabIndex = 1);
                            return;
                          }
                          Navigator.of(navContext).push(
                            MaterialPageRoute(
                              builder: (_) => InstalledAppsScreen(
                                hostName: dev.hostName,
                                isConnected: _connState ==
                                        RelayConnectionState.connected &&
                                    _relay.activeDevice?.hostId == dev.hostId,
                                appsStream: _relay.appsStream,
                                onRefreshApps: (r) =>
                                    _relay.requestInstalledApps(refresh: r),
                                onLaunchApp: _relay.launchInstalledApp,
                              ),
                            ),
                          );
                        },
                        onOpenTasks: () {
                          Navigator.of(navContext).push(
                            MaterialPageRoute(
                              builder: (_) => Scaffold(
                                appBar:
                                    AppBar(title: const Text('Task Center')),
                                body: TaskCenterScreen(
                                  tasks: _tasks,
                                  onApproval: _relay.sendTaskApproval,
                                  onCancelTask: (_) =>
                                      _relay.sendCancelCommand(),
                                ),
                              ),
                            ),
                          );
                        },
                        onOpenSettings: () => setState(() => _tabIndex = 4),
                        onAddComputer: () {
                          Navigator.of(navContext).push(
                            MaterialPageRoute(
                              builder: (_) =>
                                  PairingScreen(onPaired: _addPairedDevice),
                            ),
                          );
                        },
                        onQuickSearchCommand: (cmd) {
                          _relay.sendVoiceCommand(cmd);
                          setState(() => _tabIndex = 3);
                        },
                      ),
                      ConnectScreen(
                        devices: _devices,
                        activeDevice: _relay.activeDevice,
                        connectionState: _connState,
                        largeTargets: _largeTargets,
                        mobileHost: _mobileHost,
                        onOpenPairing: () {
                          Navigator.of(navContext).push(
                            MaterialPageRoute(
                              builder: (_) =>
                                  PairingScreen(onPaired: _addPairedDevice),
                            ),
                          );
                        },
                        onConnect: (dev) async {
                          await _relay.connect(dev);
                          if (mounted) setState(() => _tabIndex = 2);
                        },
                        onDisconnect: () => _relay.disconnect(),
                        onLockSession: () => _relay.sendInput(
                          const RemoteInputEvent(eventType: 'lock_session'),
                        ),
                        onRevokeDevice: _revokeDevice,
                        onUpdateDevice: _addPairedDevice,
                        onOpenApps: (dev) {
                          Navigator.of(navContext).push(
                            MaterialPageRoute(
                              builder: (_) => InstalledAppsScreen(
                                hostName: dev.hostName,
                                isConnected: _connState ==
                                        RelayConnectionState.connected &&
                                    _relay.activeDevice?.hostId == dev.hostId,
                                appsStream: _relay.appsStream,
                                onRefreshApps: (refresh) => _relay
                                    .requestInstalledApps(refresh: refresh),
                                onLaunchApp: _relay.launchInstalledApp,
                              ),
                            ),
                          );
                        },
                      ),
                      RemoteDesktopScreen(
                        activeDevice: _relay.activeDevice,
                        connectionState: _connState,
                        latestFrame: _latestFrame,
                        showOnScreenCursor: _prefs.showOnScreenCursor,
                        cursorScale: _prefs.cursorScale,
                        onSendInput: _relay.sendInput,
                        onChangeQuality: _relay.sendQualityPreset,
                        onVoiceCommand: _relay.sendVoiceCommand,
                        onDisconnect: () => _relay.disconnect(),
                      ),
                      VoiceScreen(
                        isConnected:
                            _connState == RelayConnectionState.connected,
                        connectedHostName: _relay.activeDevice?.hostName,
                        userName: 'You',
                        spokenResponseStream: _relay.voiceResponseStream,
                        onSubmitCommand: (text) {
                          _handleTaskUpdate({
                            'task_id':
                                'cmd-${DateTime.now().millisecondsSinceEpoch}',
                            'title': text,
                            'state':
                                _connState == RelayConnectionState.connected
                                    ? 'understanding'
                                    : 'queued',
                            'message':
                                _connState == RelayConnectionState.connected
                                    ? 'Sent to Windows agent'
                                    : 'Waiting for connection',
                          });
                          _relay.sendVoiceCommand(text);
                        },
                        onSubmitVoiceOptions: (text, model, lang) {
                          _handleTaskUpdate({
                            'task_id':
                                'cmd-${DateTime.now().millisecondsSinceEpoch}',
                            'title': text,
                            'state':
                                _connState == RelayConnectionState.connected
                                    ? 'understanding'
                                    : 'queued',
                            'message':
                                _connState == RelayConnectionState.connected
                                    ? 'Sent to Windows agent ($model • $lang)'
                                    : 'Waiting for connection',
                          });
                          _relay.sendVoiceCommand(
                            text,
                            preferredModel: model,
                            preferredLanguage: lang,
                          );
                        },
                        onCancelCommand: _relay.sendCancelCommand,
                      ),
                      SettingsScreen(
                        devices: _devices,
                        darkMode: _darkMode,
                        largeTargets: _largeTargets,
                        textScale: _textScale,
                        suggestedUpdateUrl: _relay.latestHostLanUrl,
                        prefs: _prefs,
                        onUpdatePrefs: (p) => setState(() => _prefs = p),
                        onToggleDarkMode: (v) =>
                            setState(() => _prefs = _prefs.copyWith(darkMode: v)),
                        onToggleLargeTargets: (v) => setState(
                            () => _prefs = _prefs.copyWith(largeTargets: v)),
                        onChangeTextScale: (v) => setState(
                            () => _prefs = _prefs.copyWith(textScale: v)),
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
                            if (idx == 2) {
                              _relay.sendLifecyclePaused(false);
                            }
                          },
                          destinations: const [
                            NavigationDestination(
                              icon: Icon(Icons.home_outlined),
                              selectedIcon: Icon(Icons.home_rounded),
                              label: 'Home',
                            ),
                            NavigationDestination(
                              icon: Icon(Icons.devices_outlined),
                              selectedIcon: Icon(Icons.devices),
                              label: 'Devices',
                            ),
                            NavigationDestination(
                              icon: Icon(Icons.desktop_windows_outlined),
                              selectedIcon: Icon(Icons.desktop_windows),
                              label: 'Remote',
                            ),
                            NavigationDestination(
                              icon: Icon(Icons.auto_awesome_outlined),
                              selectedIcon: Icon(Icons.auto_awesome),
                              label: 'Assistant',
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
