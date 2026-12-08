import 'dart:async';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import '../models/smartwatch.dart';

class SmartwatchManager extends ChangeNotifier {
  static const _channel = MethodChannel('com.mediazzhub.mh_assistant/smartwatch');
  static const _events = EventChannel('com.mediazzhub.mh_assistant/smartwatch_events');

  final List<SmartwatchDevice> _devices = [];
  SmartwatchDevice? _preferredWatch;
  bool _isScanning = false;
  bool _bluetoothEnabled = true;
  bool _permissionRequired = false;
  Map<String, dynamic> _phoneInfo = const {};
  StreamSubscription? _eventSub;
  final _watchActionController = StreamController<String>.broadcast();

  List<SmartwatchDevice> get devices => List.unmodifiable(_devices);
  SmartwatchDevice? get preferredWatch => _preferredWatch;
  bool get isScanning => _isScanning;
  bool get bluetoothEnabled => _bluetoothEnabled;
  bool get permissionRequired => _permissionRequired;
  Map<String, dynamic> get phoneInfo => _phoneInfo;
  Stream<String> get watchActionStream => _watchActionController.stream;

  void startListeningEvents() {
    _eventSub?.cancel();
    try {
      _eventSub = _events.receiveBroadcastStream().listen((event) {
        if (event is! Map) return;
        final type = event['type']?.toString();
        if (type == 'device_discovered' || type == 'device_updated') {
          final devMap = event['device'];
          if (devMap is Map) {
            _upsertDevice(SmartwatchDevice.fromMap(devMap));
          }
        } else if (type == 'watch_action') {
          final action = event['action']?.toString();
          if (action != null && action.isNotEmpty) {
            _watchActionController.add(action);
          }
        }
      }, onError: (_) {});
    } catch (_) {}
    loadPhoneInfo();
  }

  void _upsertDevice(SmartwatchDevice dev) {
    if (dev.address.isEmpty) return;
    final idx = _devices.indexWhere((d) => d.address == dev.address);
    if (idx >= 0) {
      _devices[idx] = dev;
    } else {
      _devices.add(dev);
    }
    if (_preferredWatch?.address == dev.address ||
        (_preferredWatch == null && dev.isConnected)) {
      _preferredWatch = dev;
    }
    notifyListeners();
  }

  Future<void> loadPhoneInfo() async {
    try {
      final info = await _channel.invokeMapMethod<String, dynamic>('getPhoneInfo');
      if (info != null) {
        _phoneInfo = info;
        notifyListeners();
      }
    } catch (_) {}
  }

  Future<void> scanWatches() async {
    _isScanning = true;
    notifyListeners();
    try {
      final res = await _channel.invokeMapMethod<String, dynamic>('scanWatches');
      if (res != null) {
        _permissionRequired = res['permissionRequired'] == true;
        _bluetoothEnabled = res['bluetoothEnabled'] != false;
        final rawList = (res['devices'] as List<dynamic>? ?? []);
        _devices
          ..clear()
          ..addAll(rawList.whereType<Map>().map(SmartwatchDevice.fromMap));
        if (_preferredWatch == null && _devices.isNotEmpty) {
          _preferredWatch = _devices.firstWhere(
            (d) => d.isConnected,
            orElse: () => _devices.first,
          );
        }
      }
    } catch (_) {}
    Future.delayed(const Duration(seconds: 7), () {
      if (_isScanning) {
        _isScanning = false;
        notifyListeners();
      }
    });
    notifyListeners();
  }

  Future<void> stopScan() async {
    _isScanning = false;
    try {
      await _channel.invokeMethod('stopScan');
    } catch (_) {}
    notifyListeners();
  }

  Future<void> connectWatch(SmartwatchDevice dev) async {
    _preferredWatch = dev;
    notifyListeners();
    try {
      await _channel.invokeMethod('connectWatch', {'address': dev.address});
    } catch (_) {}
  }

  Future<void> disconnectWatch() async {
    try {
      await _channel.invokeMethod('disconnectWatch');
    } catch (_) {}
    notifyListeners();
  }

  void selectPreferredWatch(SmartwatchDevice dev) {
    _preferredWatch = dev;
    postWatchControls(isRecording: false);
    notifyListeners();
  }

  Future<void> postWatchControls({required bool isRecording}) async {
    try {
      await _channel.invokeMethod('postWatchControls', {
        'watchName': _preferredWatch?.name ?? 'Smartwatch',
        'isRecording': isRecording,
      });
    } catch (_) {}
  }

  Future<void> postAiReplyToWatch(String title, String message) async {
    try {
      await _channel.invokeMethod('postWatchReply', {
        'title': title,
        'message': message,
      });
    } catch (_) {}
  }

  @override
  void dispose() {
    _eventSub?.cancel();
    _watchActionController.close();
    super.dispose();
  }
}
