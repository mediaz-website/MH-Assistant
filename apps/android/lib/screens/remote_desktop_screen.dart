import 'dart:async';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:speech_to_text/speech_to_text.dart';
import '../models/device.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';

class RemoteDesktopScreen extends StatefulWidget {
  final PairedDevice? activeDevice;
  final RelayConnectionState connectionState;
  final FramePacket? latestFrame;
  final ValueChanged<RemoteInputEvent> onSendInput;
  final ValueChanged<QualityPreset> onChangeQuality;
  final ValueChanged<String> onVoiceCommand;
  final VoidCallback onDisconnect;
  final VoidCallback? onResumeStream;
  final Future<void> Function()? onSendFile;
  final VoidCallback? onReceiveFile;
  final bool showOnScreenCursor;
  final double cursorScale;

  const RemoteDesktopScreen({
    super.key,
    required this.activeDevice,
    required this.connectionState,
    required this.latestFrame,
    required this.onSendInput,
    required this.onChangeQuality,
    required this.onVoiceCommand,
    required this.onDisconnect,
    this.onResumeStream,
    this.onSendFile,
    this.onReceiveFile,
    this.showOnScreenCursor = true,
    this.cursorScale = 1.0,
  });

  @override
  State<RemoteDesktopScreen> createState() => _RemoteDesktopScreenState();
}

class _RemoteDesktopScreenState extends State<RemoteDesktopScreen>
    with WidgetsBindingObserver {
  bool _touchEnabled = true;
  bool _touchpadEnabled = false;
  bool _scrollMode = false;
  bool _voiceEnabled = true;
  bool _showKeyboard = false;
  bool _landscape = false;
  Offset _cursorPos = const Offset(0.5, 0.5);
  double _padMoveDist = 0.0;
  bool _padDragHold = false;
  DateTime? _lastTapAt;
  Offset? _lastTapPos;
  bool _privacyBlackScreen = false;
  bool _holdingMic = false;
  bool _sttReady = false;
  String _liveTranscript = '';
  QualityPreset _quality = QualityPreset.auto;
  final _textController = TextEditingController();
  final FocusNode _typingFocusNode = FocusNode();
  String _prevTypedText = '';
  final TransformationController _transformCtrl = TransformationController();
  final SpeechToText _stt = SpeechToText();
  DateTime _lastFrameAt = DateTime.now();
  DateTime _lastMoveSentAt = DateTime.fromMillisecondsSinceEpoch(0);
  Timer? _streamWatchdog;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _initStt();
    widget.onResumeStream?.call();
    _streamWatchdog = Timer.periodic(const Duration(seconds: 4), (_) {
      if (!mounted) return;
      if (widget.connectionState == RelayConnectionState.connected &&
          DateTime.now().difference(_lastFrameAt).inSeconds >= 4) {
        widget.onResumeStream?.call();
      }
    });
  }

  @override
  void didUpdateWidget(covariant RemoteDesktopScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.latestFrame?.frameId != oldWidget.latestFrame?.frameId) {
      _lastFrameAt = DateTime.now();
    }
    if (widget.connectionState == RelayConnectionState.connected &&
        oldWidget.connectionState != RelayConnectionState.connected) {
      _lastFrameAt = DateTime.now();
      widget.onResumeStream?.call();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        widget.connectionState == RelayConnectionState.connected) {
      widget.onResumeStream?.call();
    }
  }

  Future<void> _initStt() async {
    try {
      final ready = await _stt.initialize();
      if (mounted) {
        setState(() => _sttReady = ready);
      } else {
        _sttReady = ready;
      }
    } catch (_) {
      _sttReady = false;
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _streamWatchdog?.cancel();
    _stt.stop();
    if (_landscape) {
      SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);
    }
    _transformCtrl.dispose();
    _typingFocusNode.dispose();
    _textController.dispose();
    super.dispose();
  }

  Future<void> _startHoldMic() async {
    setState(() {
      _holdingMic = true;
      _liveTranscript = '';
    });
    if (!_sttReady) {
      await _initStt();
    }
    if (_sttReady) {
      try {
        await _stt.listen(
          listenOptions: SpeechListenOptions(
            localeId: 'en_IN',
            partialResults: true,
            listenMode: ListenMode.dictation,
          ),
          onResult: (res) {
            if (!mounted) return;
            setState(() => _liveTranscript = res.recognizedWords);
            if (res.finalResult && res.recognizedWords.trim().isNotEmpty && _holdingMic) {
              _releaseHoldMic();
            }
          },
        );
      } catch (_) {
        if (mounted) setState(() => _holdingMic = false);
      }
    } else if (mounted) {
      setState(() => _holdingMic = false);
    }
  }

  Future<void> _releaseHoldMic() async {
    if (_sttReady) {
      try {
        await _stt.stop();
        await Future<void>.delayed(const Duration(milliseconds: 250));
      } catch (_) {}
    }
    if (mounted) {
      setState(() => _holdingMic = false);
    }
    var cmd = _liveTranscript.trim();
    if (cmd.isEmpty) {
      cmd = _stt.lastRecognizedWords.trim();
    }
    if (cmd.isNotEmpty) {
      widget.onVoiceCommand(cmd);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Voice command sent: "$cmd"'),
            duration: const Duration(seconds: 2),
          ),
        );
      }
    } else if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            _sttReady
                ? 'No speech detected. Hold mic and speak clearly.'
                : 'Microphone speech recognition unavailable. Check Mic permission.',
          ),
          duration: const Duration(seconds: 2),
        ),
      );
    }
  }

  void _toggleLandscape() {
    setState(() => _landscape = !_landscape);
    if (_landscape) {
      SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
      SystemChrome.setPreferredOrientations([
        DeviceOrientation.landscapeLeft,
        DeviceOrientation.landscapeRight,
      ]);
    } else {
      SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
      SystemChrome.setPreferredOrientations([
        DeviceOrientation.portraitUp,
        DeviceOrientation.landscapeLeft,
        DeviceOrientation.landscapeRight,
      ]);
    }
  }

  void _moveTouchpadBy(Offset delta) {
    final nx = (_cursorPos.dx + delta.dx / 320.0).clamp(0.0, 1.0);
    final ny = (_cursorPos.dy + delta.dy / 200.0).clamp(0.0, 1.0);
    setState(() => _cursorPos = Offset(nx, ny));
    final now = DateTime.now();
    if (now.difference(_lastMoveSentAt).inMilliseconds >= 25) {
      _lastMoveSentAt = now;
      widget.onSendInput(
        RemoteInputEvent(eventType: 'pointer_move', x: nx, y: ny),
      );
    }
  }

  void _clickTouchpad({String button = 'left'}) {
    widget.onSendInput(
      RemoteInputEvent(
        eventType: 'mouse_click',
        x: _cursorPos.dx,
        y: _cursorPos.dy,
        button: button,
      ),
    );
  }

  void _togglePrivacyScreen() {
    setState(() => _privacyBlackScreen = !_privacyBlackScreen);
    widget.onSendInput(
      RemoteInputEvent(
        eventType: 'privacy_black_screen',
        enabled: _privacyBlackScreen,
      ),
    );
  }

  Rect _computeImageRect(Size containerSize) {
    final fw = (widget.latestFrame?.width ?? 1280).toDouble();
    final fh = (widget.latestFrame?.height ?? 720).toDouble();
    if (containerSize.width <= 0 ||
        containerSize.height <= 0 ||
        fw <= 0 ||
        fh <= 0) {
      return Rect.fromLTWH(0, 0, containerSize.width, containerSize.height);
    }
    final containerRatio = containerSize.width / containerSize.height;
    final imageRatio = fw / fh;
    if (containerRatio > imageRatio) {
      final h = containerSize.height;
      final w = h * imageRatio;
      final ox = (containerSize.width - w) / 2.0;
      return Rect.fromLTWH(ox, 0, w, h);
    } else {
      final w = containerSize.width;
      final h = w / imageRatio;
      final oy = (containerSize.height - h) / 2.0;
      return Rect.fromLTWH(0, oy, w, h);
    }
  }

  void _sendNormalizedPointer(
    String eventType,
    Offset localPos,
    Size boxSize, {
    String button = 'left',
  }) {
    if (!_touchEnabled) return;
    final rect = _computeImageRect(boxSize);
    if (rect.width <= 0 || rect.height <= 0) return;
    final nx = ((localPos.dx - rect.left) / rect.width).clamp(0.0, 1.0);
    final ny = ((localPos.dy - rect.top) / rect.height).clamp(0.0, 1.0);
    setState(() => _cursorPos = Offset(nx, ny));
    widget.onSendInput(
      RemoteInputEvent(
        eventType: eventType,
        x: nx,
        y: ny,
        button: button,
      ),
    );
  }

  void _sendSpecialKey(String keyName) {
    widget.onSendInput(RemoteInputEvent(eventType: 'key_down', key: keyName));
    widget.onSendInput(RemoteInputEvent(eventType: 'key_up', key: keyName));
  }

  void _openLiveKeyboard() {
    if (!_showKeyboard) {
      setState(() => _showKeyboard = true);
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        _typingFocusNode.requestFocus();
        SystemChannels.textInput.invokeMethod('TextInput.show');
      }
    });
  }

  void _handleLiveTextChanged(String next) {
    final prev = _prevTypedText;
    // Find common prefix length
    var prefix = 0;
    while (prefix < prev.length &&
        prefix < next.length &&
        prev.codeUnitAt(prefix) == next.codeUnitAt(prefix)) {
      prefix++;
    }
    final deletedCount = prev.length - prefix;
    for (var i = 0; i < deletedCount; i++) {
      _sendSpecialKey('backspace');
    }
    if (next.length > prefix) {
      final added = next.substring(prefix);
      widget.onSendInput(
        RemoteInputEvent(eventType: 'key_text', text: added),
      );
    }
    _prevTypedText = next;
  }

  @override
  Widget build(BuildContext context) {
    final isConnected =
        widget.connectionState == RelayConnectionState.connected;
    final isLandscapeView =
        MediaQuery.of(context).orientation == Orientation.landscape ||
            _landscape;

    return Column(
      children: [
        if (!isLandscapeView) ...[
          // Top control bar (Portrait only)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            color: Theme.of(context).colorScheme.surface,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  DropdownButton<QualityPreset>(
                    value: _quality,
                    underline: const SizedBox.shrink(),
                    items: QualityPreset.values
                        .map((p) => DropdownMenuItem(
                              value: p,
                              child: Text(p.label),
                            ))
                        .toList(),
                    onChanged: (p) {
                      if (p == null) return;
                      setState(() => _quality = p);
                      widget.onChangeQuality(p);
                    },
                  ),
                  const SizedBox(width: 8),
                  IconButton(
                    tooltip: 'Refresh Screen Stream',
                    onPressed: isConnected ? widget.onResumeStream : null,
                    icon: const Icon(Icons.refresh_rounded),
                  ),
                  IconButton(
                    tooltip: 'Keyboard Overlay',
                    isSelected: _showKeyboard,
                    onPressed: () =>
                        setState(() => _showKeyboard = !_showKeyboard),
                    icon: Icon(_showKeyboard
                        ? Icons.keyboard_hide
                        : Icons.keyboard_alt_outlined),
                  ),
                  IconButton(
                    tooltip: 'Rotate / Landscape',
                    onPressed: _toggleLandscape,
                    icon: Icon(_landscape
                        ? Icons.screen_lock_portrait
                        : Icons.screen_rotation_outlined),
                  ),
                  IconButton(
                    tooltip: 'Privacy Black Screen',
                    onPressed: isConnected ? _togglePrivacyScreen : null,
                    icon: Icon(_privacyBlackScreen
                        ? Icons.visibility_off
                        : Icons.visibility_outlined),
                  ),
                  IconButton(
                    tooltip: 'Zoom In',
                    onPressed: () {
                      final next = (_transformCtrl.value.getMaxScaleOnAxis() + 0.5)
                          .clamp(1.0, 5.0);
                      _transformCtrl.value =
                          Matrix4.diagonal3Values(next, next, 1.0);
                    },
                    icon: const Icon(Icons.zoom_in_rounded),
                  ),
                  IconButton(
                    tooltip: 'Zoom Out',
                    onPressed: () {
                      final next = (_transformCtrl.value.getMaxScaleOnAxis() - 0.5)
                          .clamp(1.0, 5.0);
                      _transformCtrl.value = next <= 1.05
                          ? Matrix4.identity()
                          : Matrix4.diagonal3Values(next, next, 1.0);
                    },
                    icon: const Icon(Icons.zoom_out_rounded),
                  ),
                  const SizedBox(width: 4),
                  IconButton.filledTonal(
                    tooltip: 'Disconnect',
                    onPressed: isConnected ? widget.onDisconnect : null,
                    icon: const Icon(Icons.call_end, size: 18),
                  ),
                ],
              ),
            ),
          ),
          // Input Mode ON/OFF Bar (Touch / Touchpad / Voice / Typing)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            color: MhTheme.elevatedCharcoal,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  FilterChip(
                    avatar: Icon(
                      _touchEnabled ? Icons.touch_app : Icons.do_not_touch,
                      size: 16,
                    ),
                    label: Text('Touch: ${_touchEnabled ? "ON" : "OFF"}'),
                    selected: _touchEnabled,
                    onSelected: (v) => setState(() => _touchEnabled = v),
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    avatar: Icon(
                      _touchpadEnabled ? Icons.mouse : Icons.mouse_outlined,
                      size: 16,
                    ),
                    label: Text('Touchpad: ${_touchpadEnabled ? "ON" : "OFF"}'),
                    selected: _touchpadEnabled,
                    onSelected: (v) => setState(() => _touchpadEnabled = v),
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    avatar: Icon(
                      _voiceEnabled ? Icons.mic : Icons.mic_off,
                      size: 16,
                    ),
                    label: Text('Voice: ${_voiceEnabled ? "ON" : "OFF"}'),
                    selected: _voiceEnabled,
                    onSelected: (v) => setState(() {
                      _voiceEnabled = v;
                      if (!v && _holdingMic) {
                        _holdingMic = false;
                        _stt.stop();
                      }
                    }),
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    avatar: Icon(
                      _showKeyboard
                          ? Icons.keyboard
                          : Icons.keyboard_alt_outlined,
                      size: 16,
                    ),
                    label: Text('Typing: ${_showKeyboard ? "ON" : "OFF"}'),
                    selected: _showKeyboard,
                    onSelected: (v) {
                      setState(() => _showKeyboard = v);
                      if (v) {
                        WidgetsBinding.instance.addPostFrameCallback((_) {
                          _typingFocusNode.requestFocus();
                          SystemChannels.textInput.invokeMethod('TextInput.show');
                        });
                      }
                    },
                  ),
                  const SizedBox(width: 8),
                  FilterChip(
                    avatar: const Icon(Icons.swap_vert, size: 16),
                    label: Text('Scroll: ${_scrollMode ? "ON" : "OFF"}'),
                    selected: _scrollMode,
                    onSelected: (v) => setState(() => _scrollMode = v),
                  ),
                  if (widget.onSendFile != null) ...[
                    const SizedBox(width: 8),
                    ActionChip(
                      avatar: const Icon(Icons.upload_file, size: 16),
                      label: const Text('Send File'),
                      onPressed: isConnected ? () => widget.onSendFile!() : null,
                    ),
                  ],
                  if (widget.onReceiveFile != null) ...[
                    const SizedBox(width: 8),
                    ActionChip(
                      avatar: const Icon(Icons.download, size: 16),
                      label: const Text('Receive File'),
                      onPressed: isConnected ? widget.onReceiveFile : null,
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
        // Remote Screen Canvas + Floating Hold-to-Talk Mic
        Expanded(
          child: Stack(
            children: [
              Container(
                color: Colors.black,
                width: double.infinity,
                height: double.infinity,
                child: LayoutBuilder(
                  builder: (context, constraints) {
                    final size =
                        Size(constraints.maxWidth, constraints.maxHeight);
                    return InteractiveViewer(
                      transformationController: _transformCtrl,
                      panEnabled: !_scrollMode,
                      scaleEnabled: true,
                      minScale: 1.0,
                      maxScale: 5.0,
                      onInteractionEnd: (details) {
                        final scale = _transformCtrl.value.getMaxScaleOnAxis();
                        widget.onSendInput(
                          RemoteInputEvent(
                              eventType: 'zoom', zoomScale: scale),
                        );
                      },
                      child: SizedBox(
                        width: size.width,
                        height: size.height,
                        child: GestureDetector(
                          behavior: HitTestBehavior.opaque,
                          onTapUp: (d) {
                            final now = DateTime.now();
                            final prevAt = _lastTapAt;
                            final prevPos = _lastTapPos;
                            final isDouble = prevAt != null &&
                                prevPos != null &&
                                now.difference(prevAt).inMilliseconds <= 320 &&
                                (d.localPosition - prevPos).distance <= 28.0;
                            final targetPos = isDouble ? prevPos : d.localPosition;
                            _lastTapAt = isDouble ? null : now;
                            _lastTapPos = isDouble ? null : d.localPosition;
                            _sendNormalizedPointer(
                                'mouse_click', targetPos, size);
                            if (_showKeyboard) {
                              _openLiveKeyboard();
                            }
                          },
                          onLongPressStart: (d) => _sendNormalizedPointer(
                            'mouse_click',
                            d.localPosition,
                            size,
                            button: 'right',
                          ),
                          onVerticalDragUpdate: _scrollMode
                              ? (d) {
                                  final dy = (d.delta.dy * 3.0).round().clamp(-240, 240);
                                  if (dy != 0) {
                                    widget.onSendInput(
                                      RemoteInputEvent(
                                        eventType: 'mouse_scroll',
                                        x: _cursorPos.dx,
                                        y: _cursorPos.dy,
                                        deltaY: dy,
                                      ),
                                    );
                                  }
                                }
                              : null,
                          child: widget.latestFrame != null
                              ? Stack(
                                  fit: StackFit.expand,
                                  children: [
                                    Image.memory(
                                      widget.latestFrame!.jpegBytes,
                                      gaplessPlayback: true,
                                      filterQuality: FilterQuality.low,
                                      fit: BoxFit.contain,
                                    ),
                                    if (widget.showOnScreenCursor &&
                                        (_touchEnabled || _touchpadEnabled))
                                      Builder(
                                        builder: (_) {
                                          final rect = _computeImageRect(size);
                                          final cw = 18.0 * widget.cursorScale;
                                          final ch = 22.0 * widget.cursorScale;
                                          return Positioned(
                                            left: (rect.left +
                                                    _cursorPos.dx * rect.width)
                                                .clamp(0.0, size.width - cw),
                                            top: (rect.top +
                                                    _cursorPos.dy * rect.height)
                                                .clamp(0.0, size.height - ch),
                                            child: IgnorePointer(
                                              child: CustomPaint(
                                                size: Size(cw, ch),
                                                painter: _ArrowCursorPainter(),
                                              ),
                                            ),
                                          );
                                        },
                                      ),
                                  ],
                                )
                              : Center(
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    const Icon(Icons.monitor,
                                        size: 48, color: MhTheme.mutedGrey),
                                    const SizedBox(height: 12),
                                    Text(
                                      isConnected
                                          ? 'Waiting for screen frames from ${widget.activeDevice?.hostName ?? "PC"}...'
                                          : 'Connect to a paired PC from the Connect tab',
                                      style: const TextStyle(
                                          color: MhTheme.mutedGrey),
                                      textAlign: TextAlign.center,
                                    ),
                                  ],
                                ),
                              ),
                        ),
                      ),
                    );
                  },
                ),
              ),
              if (isLandscapeView)
                Positioned(
                  top: 10,
                  right: 12,
                  child: Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.65),
                      borderRadius: BorderRadius.circular(24),
                      border: Border.all(color: Colors.white24),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        IconButton(
                          tooltip: 'Voice ON/OFF',
                          onPressed: () => setState(() {
                            _voiceEnabled = !_voiceEnabled;
                            if (!_voiceEnabled && _holdingMic) {
                              _holdingMic = false;
                              _stt.stop();
                            }
                          }),
                          icon: Icon(
                            _voiceEnabled ? Icons.mic : Icons.mic_off,
                            color: _voiceEnabled ? Colors.white : Colors.grey,
                          ),
                        ),
                        IconButton(
                          tooltip: 'Touchpad ON/OFF',
                          onPressed: () => setState(
                              () => _touchpadEnabled = !_touchpadEnabled),
                          icon: Icon(
                            _touchpadEnabled
                                ? Icons.mouse
                                : Icons.mouse_outlined,
                            color:
                                _touchpadEnabled ? Colors.white : Colors.grey,
                          ),
                        ),
                        IconButton(
                          tooltip: 'Typing ON/OFF',
                          onPressed: () =>
                              setState(() => _showKeyboard = !_showKeyboard),
                          icon: Icon(
                            _showKeyboard
                                ? Icons.keyboard
                                : Icons.keyboard_alt_outlined,
                            color: _showKeyboard ? Colors.white : Colors.grey,
                          ),
                        ),
                        IconButton(
                          tooltip: 'Exit Fullscreen',
                          onPressed: _toggleLandscape,
                          icon: const Icon(
                            Icons.screen_lock_portrait,
                            color: Colors.white70,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              if (_touchpadEnabled)
                Positioned(
                  left: 14,
                  bottom: 14,
                  child: Container(
                    width: 264,
                    height: 184,
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.80),
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: Colors.white54),
                    ),
                    child: Column(
                      children: [
                        Row(
                          children: [
                            TextButton(
                              onPressed: () {
                                setState(() => _padDragHold = !_padDragHold);
                                widget.onSendInput(
                                  RemoteInputEvent(
                                    eventType: _padDragHold
                                        ? 'mouse_down'
                                        : 'mouse_up',
                                    x: _cursorPos.dx,
                                    y: _cursorPos.dy,
                                    button: 'left',
                                  ),
                                );
                              },
                              child: Text(
                                _padDragHold ? 'Drag: ON' : 'Drag: OFF',
                                style: TextStyle(
                                  fontSize: 11,
                                  color: _padDragHold
                                      ? MhTheme.electricBlue
                                      : Colors.white70,
                                ),
                              ),
                            ),
                            const Spacer(),
                            IconButton(
                              visualDensity: VisualDensity.compact,
                              tooltip: 'Scroll Up',
                              onPressed: () => widget.onSendInput(
                                const RemoteInputEvent(
                                    eventType: 'mouse_scroll', deltaY: 120),
                              ),
                              icon: const Icon(Icons.keyboard_arrow_up,
                                  size: 18, color: Colors.white),
                            ),
                            IconButton(
                              visualDensity: VisualDensity.compact,
                              tooltip: 'Scroll Down',
                              onPressed: () => widget.onSendInput(
                                const RemoteInputEvent(
                                    eventType: 'mouse_scroll', deltaY: -120),
                              ),
                              icon: const Icon(Icons.keyboard_arrow_down,
                                  size: 18, color: Colors.white),
                            ),
                          ],
                        ),
                        const Divider(height: 1, color: Colors.white24),
                        Expanded(
                          child: Listener(
                            behavior: HitTestBehavior.opaque,
                            onPointerDown: (_) => _padMoveDist = 0.0,
                            onPointerMove: (e) {
                              _padMoveDist += e.delta.distance;
                              _moveTouchpadBy(e.delta);
                            },
                            onPointerUp: (_) {
                              if (_padMoveDist < 8.0) {
                                _clickTouchpad(button: 'left');
                              }
                            },
                            child: const Center(
                              child: Text(
                                'CURSOR PAD\nDrag: Move • Tap: Click',
                                textAlign: TextAlign.center,
                                style: TextStyle(
                                  color: Colors.white70,
                                  fontSize: 11,
                                ),
                              ),
                            ),
                          ),
                        ),
                        const Divider(height: 1, color: Colors.white24),
                        Padding(
                          padding: const EdgeInsets.fromLTRB(8, 6, 8, 8),
                          child: Row(
                            children: [
                              Expanded(
                                child: OutlinedButton(
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: Colors.white,
                                    side: const BorderSide(color: Colors.white38),
                                    minimumSize: const Size(0, 34),
                                    padding: EdgeInsets.zero,
                                  ),
                                  onPressed: () =>
                                      _clickTouchpad(button: 'left'),
                                  child: const Text('Left',
                                      style: TextStyle(
                                          fontSize: 12,
                                          fontWeight: FontWeight.w700)),
                                ),
                              ),
                              const SizedBox(width: 6),
                              Expanded(
                                child: OutlinedButton(
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: Colors.white,
                                    side: const BorderSide(color: Colors.white38),
                                    minimumSize: const Size(0, 34),
                                    padding: EdgeInsets.zero,
                                  ),
                                  onPressed: () {
                                    _clickTouchpad(button: 'left');
                                    _clickTouchpad(button: 'left');
                                  },
                                  child: const Text('2x',
                                      style: TextStyle(
                                          fontSize: 12,
                                          fontWeight: FontWeight.w700)),
                                ),
                              ),
                              const SizedBox(width: 6),
                              Expanded(
                                child: OutlinedButton(
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: Colors.white,
                                    side: const BorderSide(color: Colors.white38),
                                    minimumSize: const Size(0, 34),
                                    padding: EdgeInsets.zero,
                                  ),
                                  onPressed: () =>
                                      _clickTouchpad(button: 'right'),
                                  child: const Text('Right',
                                      style: TextStyle(
                                          fontSize: 12,
                                          fontWeight: FontWeight.w700)),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              if (_voiceEnabled && _holdingMic)
                Positioned(
                  left: 16,
                  right: 88,
                  bottom: 20,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                        horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.85),
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: Colors.white54),
                    ),
                    child: Text(
                      _liveTranscript.isEmpty
                          ? 'Listening... release to run'
                          : _liveTranscript,
                      style: const TextStyle(color: Colors.white),
                    ),
                  ),
                ),
              if (_voiceEnabled)
                Positioned(
                  right: 16,
                  bottom: 16,
                child: GestureDetector(
                  onTap: () {
                    if (_holdingMic) {
                      _releaseHoldMic();
                    } else {
                      _startHoldMic();
                    }
                  },
                  onLongPressStart: (_) => _startHoldMic(),
                  onLongPressEnd: (_) => _releaseHoldMic(),
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 120),
                    width: 60,
                    height: 60,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color:
                          _holdingMic ? Colors.white : MhTheme.elevatedCharcoal,
                      border: Border.all(color: Colors.white, width: 1.8),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.5),
                          blurRadius: 10,
                          offset: const Offset(0, 4),
                        ),
                      ],
                    ),
                    child: Icon(
                      _holdingMic ? Icons.mic : Icons.mic_none,
                      size: 28,
                      color: _holdingMic ? Colors.black : Colors.white,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
        // Toggleable Keyboard Overlay
        if (_showKeyboard)
          Container(
            padding: const EdgeInsets.all(10),
            color: Theme.of(context).colorScheme.surface,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final key in [
                        'esc',
                        'tab',
                        'ctrl',
                        'alt',
                        'shift',
                        'win',
                        'enter',
                        'backspace',
                        'delete',
                        'home',
                        'end',
                        'pgup',
                        'pgdn',
                        'left',
                        'up',
                        'down',
                        'right',
                        'f1',
                        'f2',
                        'f3',
                        'f4',
                        'f5',
                        'f11',
                        'f12',
                      ])
                        Padding(
                          padding: const EdgeInsets.only(right: 6),
                          child: OutlinedButton(
                            onPressed: () => _sendSpecialKey(key),
                            child: Text(key.toUpperCase()),
                          ),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _textController,
                        focusNode: _typingFocusNode,
                        autofocus: true,
                        onTap: () {
                          _typingFocusNode.requestFocus();
                          SystemChannels.textInput.invokeMethod('TextInput.show');
                        },
                        decoration: const InputDecoration(
                          hintText: 'Tap to type to Windows...',
                          isDense: true,
                        ),
                        onChanged: _handleLiveTextChanged,
                        onSubmitted: (_) {
                          _sendSpecialKey('enter');
                          _prevTypedText = '';
                          _textController.clear();
                          _typingFocusNode.requestFocus();
                        },
                      ),
                    ),
                    const SizedBox(width: 8),
                    IconButton(
                      tooltip: 'Clear local buffer',
                      onPressed: () {
                        _prevTypedText = '';
                        _textController.clear();
                      },
                      icon: const Icon(Icons.backspace_outlined, size: 18),
                    ),
                  ],
                ),
              ],
            ),
          ),
      ],
    );
  }
}

class _ArrowCursorPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final sx = size.width / 18.0;
    final sy = size.height / 22.0;
    final path = Path()
      ..moveTo(0, 0)
      ..lineTo(0, 17 * sy)
      ..lineTo(4.5 * sx, 13.2 * sy)
      ..lineTo(7.8 * sx, 20.5 * sy)
      ..lineTo(10.5 * sx, 19.2 * sy)
      ..lineTo(7.2 * sx, 12.0 * sy)
      ..lineTo(13.0 * sx, 12.0 * sy)
      ..close();

    final fill = Paint()
      ..color = Colors.white
      ..style = PaintingStyle.fill;
    final stroke = Paint()
      ..color = Colors.black
      ..strokeWidth = 1.6
      ..strokeJoin = StrokeJoin.round
      ..style = PaintingStyle.stroke;

    canvas.drawPath(path, fill);
    canvas.drawPath(path, stroke);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
