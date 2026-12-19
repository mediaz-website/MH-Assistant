import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:web_socket_channel/web_socket_channel.dart';
import '../models/device.dart';

enum RelayConnectionState {
  disconnected,
  connecting,
  connected,
  error,
}

class FramePacket {
  final Uint8List jpegBytes;
  final int width;
  final int height;
  final int frameId;

  const FramePacket({
    required this.jpegBytes,
    required this.width,
    required this.height,
    required this.frameId,
  });
}

class VoiceReply {
  final String text;
  final String lang;

  const VoiceReply({required this.text, this.lang = 'en-IN'});
}

/// Authenticated WebSocket client for Phase 2/3 signaling & relay.
class RelayClient {
  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  PairedDevice? _activeDevice;

  final _stateController = StreamController<RelayConnectionState>.broadcast();
  final _frameController = StreamController<FramePacket>.broadcast();
  final _errorController = StreamController<String>.broadcast();
  final _taskController = StreamController<Map<String, dynamic>>.broadcast();
  final _voiceResponseController = StreamController<VoiceReply>.broadcast();
  final _appsController =
      StreamController<List<Map<String, dynamic>>>.broadcast();
  final _pcFilesController =
      StreamController<Map<String, dynamic>>.broadcast();
  final _downloadedFileController =
      StreamController<Map<String, dynamic>>.broadcast();
  final _appUpdateProgressController = StreamController<double>.broadcast();
  final _appUpdateBytesController = StreamController<Uint8List>.broadcast();
  final Map<String, Map<int, Uint8List>> _downloadBuffers = {};

  final Set<String> _repliedVoiceTaskIds = {};
  RelayConnectionState _state = RelayConnectionState.disconnected;
  String? _latestHostLanUrl;

  RelayConnectionState get state => _state;
  PairedDevice? get activeDevice => _activeDevice;
  String? get latestHostLanUrl => _latestHostLanUrl;
  Stream<RelayConnectionState> get stateStream => _stateController.stream;
  Stream<FramePacket> get frameStream => _frameController.stream;
  Stream<String> get errorStream => _errorController.stream;
  Stream<Map<String, dynamic>> get taskStream => _taskController.stream;
  Stream<VoiceReply> get voiceResponseStream => _voiceResponseController.stream;
  Stream<List<Map<String, dynamic>>> get appsStream => _appsController.stream;
  Stream<Map<String, dynamic>> get pcFilesStream => _pcFilesController.stream;
  Stream<Map<String, dynamic>> get downloadedFileStream =>
      _downloadedFileController.stream;
  Stream<double> get appUpdateProgressStream =>
      _appUpdateProgressController.stream;
  Stream<Uint8List> get appUpdateBytesStream =>
      _appUpdateBytesController.stream;

  void _setState(RelayConnectionState next) {
    _state = next;
    if (!_stateController.isClosed) {
      _stateController.add(next);
    }
  }

  Future<void> connect(PairedDevice device) async {
    await disconnect();
    _activeDevice = device;
    _setState(RelayConnectionState.connecting);

    try {
      final base = device.relayUrl.replaceAll(RegExp(r'/$'), '');
      final uri = Uri.parse('$base/ws/${device.deviceId}');
      _channel = WebSocketChannel.connect(uri);

      // Send mandatory first-frame auth envelope
      _sendEnvelope(
        msgType: 'auth',
        senderId: device.deviceId,
        targetId: 'relay',
        payload: {'token': device.token},
      );

      _sub = _channel!.stream.listen(
        _handleMessage,
        onError: (err) {
          _errorController.add('Connection error: $err');
          _setState(RelayConnectionState.error);
        },
        onDone: () {
          if (_state != RelayConnectionState.error) {
            _setState(RelayConnectionState.disconnected);
          }
        },
      );
    } catch (e) {
      _errorController.add('Unable to reach relay: $e');
      _setState(RelayConnectionState.error);
    }
  }

  /// Connect via WebSocket and wait strictly for genuine server-side `auth_ok`.
  /// Returns true ONLY when the relay server confirms authentication.
  Future<bool> connectAndWaitForAuth(
    PairedDevice device, {
    Duration timeout = const Duration(seconds: 10),
  }) async {
    if (device.token.trim().isEmpty ||
        device.token.startsWith('paired-') ||
        device.token.startsWith('host-')) {
      _errorController.add('Rejected weak or empty device credential.');
      _setState(RelayConnectionState.error);
      return false;
    }
    final completer = Completer<bool>();
    late final StreamSubscription<RelayConnectionState> stateSub;
    stateSub = stateStream.listen((st) {
      if (completer.isCompleted) return;
      if (st == RelayConnectionState.connected) {
        completer.complete(true);
      } else if (st == RelayConnectionState.error) {
        completer.complete(false);
      }
    });
    try {
      await connect(device);
      if (_state == RelayConnectionState.connected && !completer.isCompleted) {
        completer.complete(true);
      } else if (_state == RelayConnectionState.error && !completer.isCompleted) {
        completer.complete(false);
      }
      return await completer.future.timeout(timeout, onTimeout: () => false);
    } finally {
      await stateSub.cancel();
    }
  }

  void _handleMessage(dynamic raw) {
    try {
      final map = jsonDecode(raw as String) as Map<String, dynamic>;
      final msgType = map['msg_type'] as String?;
      final payload = (map['payload'] as Map<String, dynamic>?) ?? {};

      if (msgType == 'auth_ok') {
        _setState(RelayConnectionState.connected);
        sendLifecyclePaused(false);
      } else if (msgType == 'auth_error') {
        final reason = (payload['reason'] as String?) ?? 'Authentication failed.';
        _errorController.add(reason);
        _setState(RelayConnectionState.error);
        disconnect();
      } else if (msgType == 'task_update') {
        if (payload['task_id'] == 'host-lan-url') {
          final lanUrl = payload['lan_url'] as String?;
          if (lanUrl != null && lanUrl.isNotEmpty) {
            _latestHostLanUrl = lanUrl;
          }
          final mac = payload['mac_address'] as String?;
          final wol = payload['wol_capability'] as String?;
          if ((mac != null && mac.isNotEmpty) || (wol != null && wol.isNotEmpty)) {
            _taskController.add({
              'task_id': 'host-power-profile',
              'mac_address': mac ?? '',
              'wol_capability': wol ?? '',
            });
          }
        } else {
          _taskController.add(payload);
          final tid = (payload['task_id'] ?? '').toString();
          final st = (payload['state'] ?? '').toString();
          final msg = (payload['message'] ?? '').toString();
          if (tid.startsWith('voice-') &&
              (st == 'completed' || st == 'complete' || st == 'failed') &&
              msg.isNotEmpty &&
              !_repliedVoiceTaskIds.contains(tid)) {
            _repliedVoiceTaskIds.add(tid);
            _voiceResponseController.add(VoiceReply(text: msg));
          }
        }
      } else if (msgType == 'remote_update') {
        final apkUrl = (payload['apk_url'] as String?) ?? '';
        _taskController.add({
          'task_id': 'mobile-remote-update',
          'apk_url': apkUrl,
        });
      } else if (msgType == 'voice_response') {
        final text = payload['spoken_response'] as String?;
        final lang = (payload['reply_lang'] as String?) ?? 'en-IN';
        final tid = (payload['request_id'] ?? '').toString();
        if (tid.isNotEmpty) _repliedVoiceTaskIds.add(tid);
        if (text != null && text.isNotEmpty) {
          _voiceResponseController.add(VoiceReply(text: text, lang: lang));
        }
      } else if (msgType == 'apps_list') {
        final rawApps = (payload['apps'] as List<dynamic>?) ?? [];
        _appsController.add(
          rawApps.whereType<Map<String, dynamic>>().toList(),
        );
      } else if (msgType == 'pc_files_list') {
        _pcFilesController.add(payload);
      } else if (msgType == 'file_transfer_download') {
        final tid = (payload['transfer_id'] ?? 'dl').toString();
        final filename = (payload['filename'] ?? 'received_file.bin').toString();
        final chunkIdx = (payload['chunk_index'] as num?)?.toInt() ?? 0;
        final totalChunks = ((payload['total_chunks'] as num?)?.toInt() ?? 1).clamp(1, 10000);
        final b64 = (payload['data_b64'] ?? '').toString();
        final isAppUpdate = payload['is_app_update'] == true;
        final buf = _downloadBuffers.putIfAbsent(tid, () => {});
        buf[chunkIdx] = base64Decode(b64);
        if (isAppUpdate && !_appUpdateProgressController.isClosed) {
          _appUpdateProgressController.add((buf.length / totalChunks).clamp(0.0, 1.0));
        }
        if (buf.length >= totalChunks) {
          final ordered = <int>[];
          final keys = buf.keys.toList()..sort();
          for (final k in keys) {
            ordered.addAll(buf[k]!);
          }
          _downloadBuffers.remove(tid);
          final bytes = Uint8List.fromList(ordered);
          if (isAppUpdate) {
            _appUpdateBytesController.add(bytes);
          } else {
            _downloadedFileController.add({
              'name': filename,
              'bytes': bytes,
            });
          }
        }
      } else if (msgType == 'frame') {
        final b64 = payload['data_b64'] as String?;
        final meta = (payload['meta'] as Map<String, dynamic>?) ?? {};
        if (b64 != null) {
          _frameController.add(
            FramePacket(
              jpegBytes: base64Decode(b64),
              width: (meta['width'] as num?)?.toInt() ?? 1280,
              height: (meta['height'] as num?)?.toInt() ?? 720,
              frameId: (meta['frame_id'] as num?)?.toInt() ?? 0,
            ),
          );
        }
      }
    } catch (_) {
      // Ignore malformed frame
    }
  }

  void sendInput(RemoteInputEvent event) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'input',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: event.toJson(),
    );
  }

  void sendLifecyclePaused(bool paused) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'stream_control',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {'paused': paused},
    );
  }

  void sendQualityPreset(QualityPreset preset) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'stream_quality',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {
        'preset': preset.label,
        'width': preset.width,
        'height': preset.height,
        'fps': preset.fps,
      },
    );
  }

  void sendVoiceCommand(
    String transcript, {
    String? preferredModel,
    String? preferredLanguage,
    bool interruptActive = false,
  }) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'voice_command',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {
        'request_id': 'voice-${DateTime.now().millisecondsSinceEpoch}',
        'transcript': transcript,
        'conversation_id': '${dev.deviceId}-${dev.hostId}',
        'interrupt_active': interruptActive,
        if (preferredModel != null && preferredModel.isNotEmpty)
          'preferred_model': preferredModel,
        if (preferredLanguage != null && preferredLanguage.isNotEmpty)
          'preferred_language': preferredLanguage,
        'language_hint': preferredLanguage == 'Hindi' ? 'hi-IN' : 'en-IN',
        'push_to_talk_confirmed': true,
      },
    );
  }

  void sendVoiceInterrupt() {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'voice_interrupt',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {},
    );
  }

  /// Send any file (image, video, APK, document) in 192KB chunks to the connected laptop
  /// and copy it to the Windows clipboard for instant Ctrl+V paste.
  Future<int> sendFileTransfer(
    String filename,
    Uint8List bytes, {
    bool copyToClipboard = true,
  }) async {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) {
      throw StateError('Not connected to a PC');
    }
    const chunkSize = 192 * 1024;
    final totalChunks = (bytes.length / chunkSize).ceil().clamp(1, 10000);
    final transferId = 'ft-${DateTime.now().millisecondsSinceEpoch}';
    for (var i = 0; i < totalChunks; i++) {
      final start = i * chunkSize;
      final end = (start + chunkSize > bytes.length) ? bytes.length : start + chunkSize;
      final slice = bytes.sublist(start, end);
      _sendEnvelope(
        msgType: 'file_transfer',
        senderId: dev.deviceId,
        targetId: dev.hostId,
        payload: {
          'transfer_id': transferId,
          'filename': filename,
          'chunk_index': i,
          'total_chunks': totalChunks,
          'data_b64': base64Encode(slice),
          'copy_to_clipboard': copyToClipboard,
        },
      );
      if (i + 1 < totalChunks) {
        await Future<void>.delayed(const Duration(milliseconds: 25));
      }
    }
    return bytes.length;
  }

  void requestPcFiles({String folder = 'Downloads'}) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'list_pc_files',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {'folder': folder},
    );
  }

  void requestFileDownload(String filePath, {bool fromClipboard = false}) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'request_file_transfer',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {
        'transfer_id': 'dl-${DateTime.now().millisecondsSinceEpoch}',
        'path': filePath,
        'from_clipboard': fromClipboard,
      },
    );
  }

  void requestAppUpdateOverRelay() {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) {
      throw StateError('Not connected to PC');
    }
    _sendEnvelope(
      msgType: 'request_app_update',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {
        'transfer_id': 'apk-${DateTime.now().millisecondsSinceEpoch}',
      },
    );
  }

  void sendCancelCommand() {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'cancel_task',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {},
    );
  }

  void sendTaskApproval(String taskId, String? stepId, bool approved) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'task_approval',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {
        'task_id': taskId,
        'step_id': ?stepId,
        'approved': approved,
      },
    );
  }

  void requestInstalledApps({bool refresh = false}) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'list_apps',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {'refresh': refresh},
    );
  }

  void launchInstalledApp(String appIdOrName) {
    final dev = _activeDevice;
    if (dev == null || _state != RelayConnectionState.connected) return;
    _sendEnvelope(
      msgType: 'launch_app',
      senderId: dev.deviceId,
      targetId: dev.hostId,
      payload: {'app_id': appIdOrName},
    );
  }

  void _sendEnvelope({
    required String msgType,
    required String senderId,
    required String targetId,
    required Map<String, dynamic> payload,
  }) {
    final ch = _channel;
    if (ch == null) return;
    ch.sink.add(
      jsonEncode({
        'msg_type': msgType,
        'sender_id': senderId.toLowerCase(),
        'target_id': targetId.toLowerCase(),
        'payload': payload,
      }),
    );
  }

  Future<void> disconnect() async {
    final dev = _activeDevice;
    if (dev != null && _channel != null) {
      try {
        _sendEnvelope(
          msgType: 'disconnect',
          senderId: dev.deviceId,
          targetId: dev.hostId,
          payload: {},
        );
      } catch (_) {}
    }
    await _sub?.cancel();
    _sub = null;
    await _channel?.sink.close();
    _channel = null;
    _activeDevice = null;
    _setState(RelayConnectionState.disconnected);
  }

  void dispose() {
    disconnect();
    _stateController.close();
    _frameController.close();
    _errorController.close();
    _taskController.close();
    _voiceResponseController.close();
  }
}
