import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:ui' as ui;
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

/// Allows this Android phone to act as a remote host on the Cloudflare relay
/// so another Mobile (Mobile-to-Mobile) or PC (PC-to-Mobile) can connect,
/// view status frames, and send commands/text/clicks.
class MobileHostService extends ChangeNotifier {
  static const String defaultRelayUrl = 'wss://relay.mediazhub.com';

  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  WebSocketChannel? _codeChannel;
  StreamSubscription? _codeSub;
  Timer? _frameTimer;

  bool _running = false;
  String _hostId = '';
  String _pairingCode = '';
  String _relayUrl = defaultRelayUrl;
  String _lastEvent = 'Waiting for remote controller...';
  final Set<String> _peers = {};
  int _frameId = 0;

  bool get isRunning => _running;
  String get hostId => _hostId;
  String get pairingCode => _pairingCode;
  String get relayUrl => _relayUrl;
  String get lastEvent => _lastEvent;
  int get connectedPeerCount => _peers.length;

  String get pairLink {
    if (_hostId.isEmpty || _pairingCode.isEmpty) return '';
    final q = Uri(
      queryParameters: {
        'host_id': _hostId,
        'host_name': 'Android Phone',
        'relay_url': _relayUrl,
        'code': _pairingCode,
      },
    ).query;
    return 'mhpair://pair?$q';
  }

  void _ensureIdentity() {
    if (_hostId.isEmpty) {
      final r = Random();
      _hostId =
          'mobile-${(1000 + r.nextInt(8999))}-${DateTime.now().millisecondsSinceEpoch.remainder(10000)}';
    }
    if (_pairingCode.isEmpty) {
      _pairingCode = (100000 + Random().nextInt(900000)).toString();
    }
  }

  Future<void> start({String? relayUrl}) async {
    if (_running) return;
    _ensureIdentity();
    _relayUrl = (relayUrl ?? defaultRelayUrl).replaceAll(RegExp(r'/$'), '');
    _running = true;
    _lastEvent = 'Connecting to relay...';
    notifyListeners();

    try {
      final uri = Uri.parse('$_relayUrl/ws/$_hostId');
      _channel = WebSocketChannel.connect(uri);
      _send({
        'msg_type': 'auth',
        'sender_id': _hostId,
        'target_id': 'relay',
        'payload': {'token': 'host-$_hostId'},
      });

      _sub = _channel!.stream.listen(
        _onMessage,
        onError: (err) {
          _lastEvent = 'Host error: $err';
          notifyListeners();
        },
        onDone: () {
          if (_running) {
            _running = false;
            _peers.clear();
            _frameTimer?.cancel();
            _lastEvent = 'Mobile Host stopped';
            notifyListeners();
          }
        },
      );

      _frameTimer = Timer.periodic(
        const Duration(seconds: 1),
        (_) => _broadcastStatusFrame(),
      );
      _startCodeListener();
    } catch (e) {
      _running = false;
      _lastEvent = 'Failed to start: $e';
      notifyListeners();
    }
  }

  void _startCodeListener() {
    final codePeerId = 'code-${_pairingCode.toLowerCase()}';
    try {
      final uri = Uri.parse('$_relayUrl/ws/$codePeerId');
      _codeChannel = WebSocketChannel.connect(uri);
      _codeChannel!.sink.add(jsonEncode({
        'msg_type': 'auth',
        'sender_id': codePeerId,
        'target_id': 'relay',
        'payload': {'token': codePeerId},
      }));
      _codeSub = _codeChannel!.stream.listen((raw) {
        if (raw is! String) return;
        try {
          final data = jsonDecode(raw) as Map<String, dynamic>;
          if (data['msg_type'] == 'pair_lookup') {
            _codeChannel?.sink.add(jsonEncode({
              'msg_type': 'pair_info',
              'sender_id': codePeerId,
              'target_id': data['sender_id'] ?? '',
              'payload': {
                'host_id': _hostId,
                'host_name': 'Android Phone',
                'relay_url': _relayUrl,
                'code': _pairingCode,
                'token': 'paired-$_pairingCode',
              },
            }));
          }
        } catch (_) {}
      });
    } catch (_) {}
  }

  Future<void> stop() async {
    _running = false;
    _peers.clear();
    _frameTimer?.cancel();
    _frameTimer = null;
    await _codeSub?.cancel();
    _codeSub = null;
    await _codeChannel?.sink.close();
    _codeChannel = null;
    await _sub?.cancel();
    _sub = null;
    await _channel?.sink.close();
    _channel = null;
    _lastEvent = 'Mobile Host stopped';
    notifyListeners();
  }

  void _send(Map<String, dynamic> msg) {
    try {
      _channel?.sink.add(jsonEncode(msg));
    } catch (_) {}
  }

  void _onMessage(dynamic raw) {
    if (raw is! String) return;
    try {
      final data = jsonDecode(raw) as Map<String, dynamic>;
      final type = data['msg_type'] as String? ?? '';
      final sender = data['sender_id'] as String? ?? '';
      final payload = (data['payload'] as Map<String, dynamic>?) ?? {};

      if (type == 'auth_ok') {
        _lastEvent = 'Ready on Relay ($_hostId)';
        notifyListeners();
        return;
      }
      if (sender.isNotEmpty && sender != 'relay') {
        _peers.add(sender);
      }

      if (type == 'stream_control') {
        _broadcastStatusFrame();
      } else if (type == 'list_apps') {
        _send({
          'msg_type': 'apps_list',
          'sender_id': _hostId,
          'target_id': sender,
          'payload': {
            'apps': [
              {'app_id': 'mobile:clipboard', 'name': 'Copy Status to Clipboard'},
              {'app_id': 'mobile:ping', 'name': 'Ping / Vibrate Phone'},
            ],
          },
        });
      } else if (type == 'launch_app') {
        final appId = payload['app_id'] as String? ?? '';
        if (appId == 'mobile:ping') {
          HapticFeedback.heavyImpact();
          _lastEvent = 'Remote Ping from $sender';
        } else if (appId == 'mobile:clipboard') {
          Clipboard.setData(ClipboardData(text: 'MH Mobile Host $_hostId'));
          _lastEvent = 'Copied Mobile Host ID by $sender';
        }
        notifyListeners();
      } else if (type == 'input') {
        final et = payload['event_type'] as String? ?? '';
        if (et == 'key_text' && payload['text'] != null) {
          final txt = payload['text'].toString();
          Clipboard.setData(ClipboardData(text: txt));
          _lastEvent = 'Remote text ($sender): $txt';
        } else if (et == 'mouse_click') {
          HapticFeedback.lightImpact();
          _lastEvent = 'Remote tap ($sender) at '
              '(${(payload['x'] ?? 0).toString()}, ${(payload['y'] ?? 0).toString()})';
        } else if (et.isNotEmpty) {
          _lastEvent = 'Remote input ($sender): $et';
        }
        notifyListeners();
        _broadcastStatusFrame();
      } else if (type == 'voice_command') {
        final transcript = payload['transcript'] as String? ?? '';
        _lastEvent = 'Remote command ($sender): $transcript';
        notifyListeners();
        _send({
          'msg_type': 'task_update',
          'sender_id': _hostId,
          'target_id': sender,
          'payload': {
            'task_id': payload['request_id'] ?? 'mobile-cmd',
            'title': 'Mobile Host',
            'state': 'completed',
            'message': 'Executed on Android ($hostId): $transcript',
          },
        });
        _broadcastStatusFrame();
      } else if (type == 'disconnect') {
        _peers.remove(sender);
        notifyListeners();
      }
    } catch (_) {}
  }

  Future<void> _broadcastStatusFrame() async {
    if (!_running || _peers.isEmpty) return;
    final bytes = await _renderStatusPng();
    if (bytes == null) return;
    final b64 = base64Encode(bytes);
    _frameId++;
    for (final peer in _peers.toList()) {
      _send({
        'msg_type': 'frame',
        'sender_id': _hostId,
        'target_id': peer,
        'payload': {
          'frame_id': _frameId,
          'width': 640,
          'height': 360,
          'data_b64': b64,
        },
      });
    }
  }

  Future<Uint8List?> _renderStatusPng() async {
    try {
      const w = 640.0;
      const h = 360.0;
      final recorder = ui.PictureRecorder();
      final canvas = Canvas(recorder, const Rect.fromLTWH(0, 0, w, h));
      canvas.drawRect(
        const Rect.fromLTWH(0, 0, w, h),
        Paint()..color = const Color(0xFF0E0E10),
      );
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          const Rect.fromLTWH(24, 24, w - 48, h - 48),
          const Radius.circular(18),
        ),
        Paint()..color = const Color(0xFF1A1A20),
      );

      void drawText(String text, double y, double size, Color color,
          {FontWeight weight = FontWeight.w600}) {
        final pb = ui.ParagraphBuilder(
          ui.ParagraphStyle(textAlign: TextAlign.left, maxLines: 2),
        )
          ..pushStyle(ui.TextStyle(color: color, fontSize: size, fontWeight: weight))
          ..addText(text);
        final p = pb.build()..layout(const ui.ParagraphConstraints(width: w - 96));
        canvas.drawParagraph(p, Offset(48, y));
      }

      drawText('MH Assistant • Mobile Host', 52, 24, Colors.white,
          weight: FontWeight.w800);
      drawText('Host ID: $_hostId', 96, 16, const Color(0xFF60A5FA));
      drawText('Connected Peers: ${_peers.length}', 128, 16, Colors.white70);
      drawText('Last Activity: $_lastEvent', 174, 18, Colors.white);
      drawText('Send commands, text, or taps from Mobile or PC.', 256, 14,
          const Color(0xFF9CA3AF));

      final pic = recorder.endRecording();
      final img = await pic.toImage(w.toInt(), h.toInt());
      final bd = await img.toByteData(format: ui.ImageByteFormat.png);
      return bd?.buffer.asUint8List();
    } catch (_) {
      return null;
    }
  }

  @override
  void dispose() {
    _frameTimer?.cancel();
    _codeSub?.cancel();
    _codeChannel?.sink.close();
    _sub?.cancel();
    _channel?.sink.close();
    super.dispose();
  }
}
