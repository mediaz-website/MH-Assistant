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
import 'screens/splash_screen.dart';
import 'screens/task_center_screen.dart';
import 'screens/voice_screen.dart';
import 'services/mobile_host_service.dart';
import 'services/relay_client.dart';
import 'package:flutter/services.dart';
import 'services/secure_store.dart';
import 'services/update_service.dart';
import 'services/wake_service.dart';
import 'theme/mh_theme.dart';
import 'widgets/mobile_mini_assistant.dart';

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
  static const _siyaStopChannel = MethodChannel('com.mediazzhub.mh_assistant/siya');
  List<PairedDevice> _devices = [];
  final List<TaskItem> _tasks = [];
  RelayConnectionState _connState = RelayConnectionState.disconnected;
  FramePacket? _latestFrame;

  int _tabIndex = 0;
  bool _splashDone = false;
  bool _updateAvailable = false;
  String _updateMessage = 'Already Updated (v${AppUpdateService.appVersion})';
  AppPreferences _prefs = const AppPreferences();
  bool get _darkMode => _prefs.darkMode;
  bool get _largeTargets => _prefs.largeTargets;
  double get _textScale => _prefs.textScale;

  StreamSubscription? _stateSub;
  StreamSubscription? _frameSub;
  StreamSubscription? _errSub;
  StreamSubscription? _taskSub;
  StreamSubscription? _dlSub;
  StreamSubscription<Uri>? _linkSub;

  @override
  void initState() {
    super.initState();
    _splashDone = !widget.showSplash;
    WidgetsBinding.instance.addObserver(this);
    _loadDevices();
    _initDeepLinks();
    _checkAppUpdate();
    _siyaStopChannel.invokeMethod('stopSiyaWake').catchError((_) => null);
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
    _dlSub = _relay.downloadedFileStream.listen((fileData) async {
      final name = (fileData['name'] ?? 'received_file.bin').toString();
      final bytes = fileData['bytes'] as Uint8List?;
      if (bytes == null) return;
      try {
        const ch = MethodChannel('com.mediazzhub.mh_assistant/bluetooth');
        final saved = await ch.invokeMethod<String>('saveReceivedFile', {
          'name': name,
          'bytes': bytes,
        });
        if (mounted) {
          ScaffoldMessenger.maybeOf(context)?.showSnackBar(
            SnackBar(content: Text('$name received & saved to ${saved ?? "Downloads/MH-Transfers"}!')),
          );
        }
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.maybeOf(context)?.showSnackBar(
            SnackBar(content: Text('Save failed for $name: $e')),
          );
        }
      }
    });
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
    if (payload.hostId.trim().isEmpty ||
        payload.pairingCode.trim().isEmpty ||
        payload.relayUrl.trim().isEmpty) {
      return;
    }
    if (DateTime.now().toUtc().isAfter(payload.expiresAt.toUtc())) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Pairing link expired — generate a new QR on MH Assistant PC.'),
          ),
        );
      }
      return;
    }
    // Launch unified PairingScreen with validated payload instead of fabricating a permanent paired-<code> token.
    if (mounted) {
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => PairingScreen(
            onPaired: _addPairedDevice,
            initialPayload: payload,
            relayClient: _relay,
          ),
        ),
      );
    }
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
    final hist = await widget.tokenStore.loadPairingHistory();
    final isBlocked = hist.any((h) => h['hostId'] == device.hostId && h['blocked'] == true);
    if (isBlocked) return;

    final updated = [
      device,
      ..._devices.where((d) => d.hostId != device.hostId),
    ];
    await widget.tokenStore.saveDevices(updated);
    final nowIso = DateTime.now().toIso8601String();
    final newHist = [
      {
        'hostId': device.hostId,
        'hostName': device.hostName,
        'relayUrl': device.relayUrl,
        'pairedAt': nowIso,
        'lastSeen': nowIso,
        'status': 'paired',
        'blocked': false,
      },
      ...hist.where((h) => h['hostId'] != device.hostId),
    ];
    await widget.tokenStore.savePairingHistory(newHist);
    if (mounted) setState(() => _devices = updated);
    // Automatically initiate authenticated Relay WebSocket connection if not already active for this host.
    if (widget.showSplash &&
        (_relay.activeDevice?.hostId != device.hostId ||
            _connState != RelayConnectionState.connected)) {
      unawaited(_relay.connect(device));
    }
  }

  Future<void> _openPairingHistoryDialog(BuildContext navContext) async {
    var hist = await widget.tokenStore.loadPairingHistory();
    if (hist.isEmpty && _devices.isNotEmpty) {
      final nowIso = DateTime.now().toIso8601String();
      hist = _devices
          .map((d) => {
                'hostId': d.hostId,
                'hostName': d.hostName,
                'relayUrl': d.relayUrl,
                'pairedAt': nowIso,
                'lastSeen': nowIso,
                'status': 'paired',
                'blocked': false,
              })
          .toList();
      await widget.tokenStore.savePairingHistory(hist);
    }
    if (!navContext.mounted) return;
    showDialog<void>(
      context: navContext,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlgState) => AlertDialog(
          title: const Text('Pairing History'),
          content: SizedBox(
            width: 340,
            height: 280,
            child: hist.isEmpty
                ? const Center(child: Text('Koi pairing history nahi mili.'))
                : ListView.builder(
                    itemCount: hist.length,
                    itemBuilder: (_, i) {
                      final h = hist[i];
                      final hid = (h['hostId'] ?? '').toString();
                      final name = (h['hostName'] ?? hid).toString();
                      final st = (h['status'] ?? 'paired').toString().toUpperCase();
                      final blocked = h['blocked'] == true;
                      return ListTile(
                        dense: true,
                        title: Text('$name ($st)'),
                        subtitle: Text('${h['relayUrl'] ?? ''}\n${(h['lastSeen'] ?? '').toString().split('.').first}'),
                        trailing: PopupMenuButton<String>(
                          onSelected: (action) async {
                            if (action == 'unpair') {
                              final match = _devices.where((d) => d.hostId == hid).toList();
                              if (match.isNotEmpty) await _revokeDevice(match.first);
                              h['status'] = 'unpaired';
                            } else if (action == 'block') {
                              final match = _devices.where((d) => d.hostId == hid).toList();
                              if (match.isNotEmpty) await _revokeDevice(match.first);
                              h['status'] = 'blocked';
                              h['blocked'] = true;
                            } else if (action == 'unblock') {
                              h['status'] = 'unpaired';
                              h['blocked'] = false;
                            }
                            await widget.tokenStore.savePairingHistory(hist);
                            setDlgState(() {});
                          },
                          itemBuilder: (_) => [
                            const PopupMenuItem(value: 'unpair', child: Text('Unpair')),
                            if (!blocked)
                              const PopupMenuItem(value: 'block', child: Text('Block'))
                            else
                              const PopupMenuItem(value: 'unblock', child: Text('Unblock')),
                          ],
                        ),
                      );
                    },
                  ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
          ],
        ),
      ),
    );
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
    _dlSub?.cancel();
    _linkSub?.cancel();
    _mobileHost.dispose();
    _relay.dispose();
    super.dispose();
  }

  Future<void> _checkAppUpdate() async {
    final res = await AppUpdateService.checkForUpdate(hostUrl: _relay.latestHostLanUrl);
    if (!mounted) return;
    setState(() {
      _updateAvailable = res['updateAvailable'] == true;
      _updateMessage = (res['message'] ?? _updateMessage).toString();
    });
  }

  void _maybeSwitchToRemoteScreen(String command) {
    if (_connState != RelayConnectionState.connected) return;
    final low = command.toLowerCase();
    const pcKeywords = [
      'laptop',
      'pc',
      'computer',
      'remote screen',
      'screen par',
      'photoshop',
      'premiere',
      'after effects',
      'chrome',
      'excel',
      'folder',
      'desktop',
    ];
    if (pcKeywords.any(low.contains)) {
      setState(() => _tabIndex = 2);
    }
  }

  Future<void> _onBellPressed(BuildContext navContext) async {
    await _checkAppUpdate();
    if (!navContext.mounted) return;
    if (!_updateAvailable) {
      showDialog<void>(
        context: navContext,
        builder: (ctx) => AlertDialog(
          title: const Text('App Update'),
          content: Text(_updateMessage),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('OK')),
          ],
        ),
      );
      return;
    }
    showDialog<void>(
      context: navContext,
      builder: (ctx) => AlertDialog(
        title: const Text('New Update Available'),
        content: Text('$_updateMessage\n\nKya aap abhi latest version install karna chahte hain?'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Later')),
          ElevatedButton(
            onPressed: () async {
              Navigator.pop(ctx);
              try {
                final msg = await AppUpdateService.downloadAndInstallUpdate(
                  _relay.latestHostLanUrl,
                );
                if (navContext.mounted) {
                  ScaffoldMessenger.maybeOf(navContext)?.showSnackBar(SnackBar(content: Text(msg)));
                }
              } catch (e) {
                if (navContext.mounted) {
                  ScaffoldMessenger.maybeOf(navContext)?.showSnackBar(
                    SnackBar(content: Text('Update check: $e')),
                  );
                }
              }
            },
            child: const Text('Update Now'),
          ),
        ],
      ),
    );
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
                            IconButton(
                              tooltip: _updateAvailable ? 'New Update Available' : 'Check Updates',
                              onPressed: () => _onBellPressed(navContext),
                              icon: Stack(
                                clipBehavior: Clip.none,
                                children: [
                                  Icon(
                                    _updateAvailable
                                        ? Icons.notifications_active
                                        : Icons.notifications_none,
                                    color: _updateAvailable ? const Color(0xFFFBBF24) : null,
                                  ),
                                  if (_updateAvailable)
                                    Positioned(
                                      right: -1,
                                      top: -1,
                                      child: Container(
                                        width: 8,
                                        height: 8,
                                        decoration: const BoxDecoration(
                                          color: Colors.redAccent,
                                          shape: BoxShape.circle,
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ),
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
                                const Divider(),
                                ListTile(
                                  leading: const Icon(Icons.history_rounded),
                                  title: const Text('Pairing History (Unpair / Block)'),
                                  subtitle: const Text('Always-paired devices & access control'),
                                  onTap: () {
                                    Navigator.pop(navContext);
                                    _openPairingHistoryDialog(navContext);
                                  },
                                ),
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
                  body: Stack(
                    children: [
                      TweenAnimationBuilder<double>(
                        key: ValueKey(_tabIndex),
                        tween: Tween(begin: 0.0, end: 1.0),
                        duration: const Duration(milliseconds: 220),
                        curve: Curves.easeOutCubic,
                        builder: (context, t, child) {
                          return Opacity(
                            opacity: t,
                            child: Transform.translate(
                              offset: Offset(0, (1 - t) * 8),
                              child: child,
                            ),
                          );
                        },
                        child: IndexedStack(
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
                                  PairingScreen(
                                    onPaired: _addPairedDevice,
                                    relayClient: _relay,
                                  ),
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
                                  PairingScreen(
                                    onPaired: _addPairedDevice,
                                    relayClient: _relay,
                                  ),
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
                        onVoiceCommand: (text) {
                          _relay.sendLifecyclePaused(false);
                          _relay.sendVoiceCommand(
                            text,
                            preferredLanguage: 'Hinglish',
                            interruptActive: true,
                          );
                        },
                        onDisconnect: () => _relay.disconnect(),
                        onResumeStream: () => _relay.sendLifecyclePaused(false),
                        onSendFile: () async {
                          try {
                            const ch = MethodChannel('com.mediazzhub.mh_assistant/bluetooth');
                            final res = await ch.invokeMapMethod<String, dynamic>('pickFileForTransfer');
                            if (res == null) return;
                            final name = (res['name'] ?? 'file').toString();
                            final bytes = res['bytes'] as Uint8List?;
                            if (bytes == null || bytes.isEmpty) return;
                            await _relay.sendFileTransfer(name, bytes, copyToClipboard: true);
                            if (navContext.mounted) {
                              ScaffoldMessenger.maybeOf(navContext)?.showSnackBar(
                                SnackBar(content: Text('$name sent & copied to laptop clipboard (Ctrl+V to paste)!')),
                              );
                            }
                          } catch (e) {
                            if (navContext.mounted) {
                              ScaffoldMessenger.maybeOf(navContext)?.showSnackBar(
                                SnackBar(content: Text('File transfer error: $e')),
                              );
                            }
                          }
                        },
                        onReceiveFile: () {
                          String selectedFolder = 'Downloads';
                          _relay.requestPcFiles(folder: selectedFolder);
                          showModalBottomSheet<void>(
                            context: navContext,
                            isScrollControlled: true,
                            backgroundColor: const Color(0xFF141418),
                            builder: (sheetCtx) {
                              return StatefulBuilder(
                                builder: (ctx, setSheetState) {
                                  const folders = [
                                    'Downloads',
                                    'Desktop',
                                    'Documents',
                                    'Pictures',
                                    'MH-Transfers',
                                    'Clipboard',
                                  ];
                                  return SafeArea(
                                    child: SizedBox(
                                      height: MediaQuery.of(ctx).size.height * 0.65,
                                      child: Column(
                                        children: [
                                          Padding(
                                            padding: const EdgeInsets.fromLTRB(16, 14, 12, 8),
                                            child: Row(
                                              children: [
                                                const Icon(Icons.download, size: 20),
                                                const SizedBox(width: 8),
                                                const Expanded(
                                                  child: Text(
                                                    'Receive File from PC',
                                                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
                                                  ),
                                                ),
                                                IconButton(
                                                  icon: const Icon(Icons.refresh),
                                                  onPressed: () => _relay.requestPcFiles(folder: selectedFolder),
                                                ),
                                              ],
                                            ),
                                          ),
                                          SizedBox(
                                            height: 40,
                                            child: ListView.separated(
                                              scrollDirection: Axis.horizontal,
                                              padding: const EdgeInsets.symmetric(horizontal: 12),
                                              itemCount: folders.length,
                                              separatorBuilder: (_, _) => const SizedBox(width: 8),
                                              itemBuilder: (_, idx) {
                                                final f = folders[idx];
                                                return ChoiceChip(
                                                  label: Text(f),
                                                  selected: selectedFolder == f,
                                                  onSelected: (_) {
                                                    setSheetState(() => selectedFolder = f);
                                                    _relay.requestPcFiles(folder: f);
                                                  },
                                                );
                                              },
                                            ),
                                          ),
                                          const SizedBox(height: 8),
                                          Expanded(
                                            child: StreamBuilder<Map<String, dynamic>>(
                                              stream: _relay.pcFilesStream,
                                              builder: (_, snap) {
                                                if (!snap.hasData) {
                                                  return const Center(child: CircularProgressIndicator());
                                                }
                                                final files = (snap.data!['files'] as List<dynamic>?) ?? [];
                                                if (files.isEmpty) {
                                                  return const Center(
                                                    child: Text('No files found in this folder.'),
                                                  );
                                                }
                                                return ListView.builder(
                                                  itemCount: files.length,
                                                  itemBuilder: (_, i) {
                                                    final item = files[i] as Map<String, dynamic>;
                                                    final name = (item['name'] ?? 'file').toString();
                                                    final fpath = (item['path'] ?? '').toString();
                                                    final size = (item['size'] as num?)?.toInt() ?? 0;
                                                    final sizeLabel = size >= 1024 * 1024
                                                        ? '${(size / (1024 * 1024)).toStringAsFixed(1)} MB'
                                                        : '${(size / 1024).ceil()} KB';
                                                    return ListTile(
                                                      leading: const Icon(Icons.insert_drive_file_outlined),
                                                      title: Text(name, maxLines: 1, overflow: TextOverflow.ellipsis),
                                                      subtitle: Text(sizeLabel),
                                                      trailing: const Icon(Icons.download_for_offline),
                                                      onTap: () {
                                                        _relay.requestFileDownload(fpath);
                                                        Navigator.of(ctx).pop();
                                                        ScaffoldMessenger.maybeOf(navContext)?.showSnackBar(
                                                          SnackBar(content: Text('Receiving $name from PC...')),
                                                        );
                                                      },
                                                    );
                                                  },
                                                );
                                              },
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                  );
                                },
                              );
                            },
                          );
                        },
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
                          _maybeSwitchToRemoteScreen(text);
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
                          _maybeSwitchToRemoteScreen(text);
                        },
                        onCancelCommand: _relay.sendCancelCommand,
                      ),
                      SettingsScreen(
                        devices: _devices,
                        darkMode: _darkMode,
                        largeTargets: _largeTargets,
                        textScale: _textScale,
                        suggestedUpdateUrl: _relay.latestHostLanUrl,
                        isConnected: _connState == RelayConnectionState.connected,
                        onRelayUpdate: ({onProgress}) async {
                          final progSub = _relay.appUpdateProgressStream.listen((p) {
                            onProgress?.call(p);
                          });
                          try {
                            final futureBytes = _relay.appUpdateBytesStream.first.timeout(
                              const Duration(seconds: 90),
                            );
                            _relay.requestAppUpdateOverRelay();
                            final bytes = await futureBytes;
                            onProgress?.call(1.0);
                            return await AppUpdateService.installApkBytes(bytes);
                          } finally {
                            await progSub.cancel();
                          }
                        },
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
                  ),
                      if (!isRemoteLandscape)
                        MobileMiniAssistant(
                          darkMode: _darkMode,
                          isConnected: _connState == RelayConnectionState.connected,
                          aiReplies: _relay.voiceResponseStream.map((r) => r.text),
                          onSendCommand: (cmd) {
                            _relay.sendLifecyclePaused(false);
                            _relay.sendVoiceCommand(cmd, preferredLanguage: 'Hinglish');
                          },
                          onToggleTheme: () => setState(
                            () => _prefs = _prefs.copyWith(darkMode: !_prefs.darkMode),
                          ),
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
