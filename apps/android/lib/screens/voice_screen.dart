import 'dart:async';
import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:material_ui/material_ui.dart';
import 'package:speech_to_text/speech_to_text.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';

class VoiceHistoryEntry {
  final String transcript;
  final String response;
  final String route;
  final String senderName;
  final String pcName;
  final DateTime timestamp;

  const VoiceHistoryEntry({
    required this.transcript,
    required this.response,
    required this.route,
    this.senderName = 'You',
    this.pcName = 'MH Assistant',
    required this.timestamp,
  });

  Map<String, dynamic> toJson() => {
        'transcript': transcript,
        'response': response,
        'route': route,
        'senderName': senderName,
        'pcName': pcName,
        'timestamp': timestamp.toIso8601String(),
      };

  factory VoiceHistoryEntry.fromJson(Map<String, dynamic> json) => VoiceHistoryEntry(
        transcript: (json['transcript'] ?? '').toString(),
        response: (json['response'] ?? '').toString(),
        route: (json['route'] ?? 'AI_PLANNER').toString(),
        senderName: (json['senderName'] ?? 'You').toString(),
        pcName: (json['pcName'] ?? 'MH Assistant').toString(),
        timestamp: DateTime.tryParse((json['timestamp'] ?? '').toString()) ?? DateTime.now(),
      );
}

/// Phase 5: WhatsApp-style Live Voice + Text Chat screen with live STT typing,
/// Bluetooth audio routing, 4-model fallback, Indian voice TTS, and persistent history.
class VoiceScreen extends StatefulWidget {
  final bool isConnected;
  final String? connectedHostName;
  final String userName;
  final Stream<VoiceReply>? spokenResponseStream;
  final ValueChanged<String> onSubmitCommand;
  final void Function(String text, String model, String language)? onSubmitVoiceOptions;
  final VoidCallback onCancelCommand;

  const VoiceScreen({
    super.key,
    required this.isConnected,
    this.connectedHostName,
    this.userName = 'You',
    this.spokenResponseStream,
    required this.onSubmitCommand,
    this.onSubmitVoiceOptions,
    required this.onCancelCommand,
  });

  @override
  State<VoiceScreen> createState() => _VoiceScreenState();
}

class _VoiceScreenState extends State<VoiceScreen> {
  static const _btChannel = MethodChannel('com.mediazzhub.mh_assistant/bluetooth');
  static const List<String> _models = [
    'gemini-3.5-flash-lite',
    'gemini-3.5-flash',
    'gemini-3.0-flash',
    'gemini-2.5-flash-lite',
    'gemini-2.5-pro',
    'gemini-2.0-flash',
  ];
  static const List<String> _languages = ['Hinglish', 'Hindi', 'English'];

  bool _isHoldingMic = false;
  bool _liveMode = false;
  bool _isSpeaking = false;
  bool _isMuted = false;
  bool _continuousMode = true;
  bool _ttsEnabled = true;
  bool _sttAvailable = false;
  bool _btScoOn = false;
  bool _waitingReply = false;
  double _speechRate = 0.5;
  double _speechPitch = 1.0;
  String _livePartialText = '';
  List<Map<String, dynamic>> _btDevices = [];

  String _selectedModel = 'gemini-3.5-flash-lite';
  String _selectedLanguage = 'Hinglish';
  late String _displayUserName;

  final _transcriptController = TextEditingController();
  final _scrollController = ScrollController();
  final List<VoiceHistoryEntry> _history = [];
  final SpeechToText _stt = SpeechToText();
  final FlutterTts _tts = FlutterTts();
  Timer? _slowTimer;

  String get _pcDisplayName {
    final host = widget.connectedHostName?.trim() ?? '';
    return host.isNotEmpty ? host : 'MH Assistant PC';
  }

  @override
  void initState() {
    super.initState();
    _displayUserName = widget.userName;
    _loadHistory();
    _initAudio();
    _refreshBluetooth();
    _tts.setCompletionHandler(() {
      if (!mounted) return;
      setState(() => _isSpeaking = false);
      if (_liveMode && _continuousMode && !_isMuted && !_waitingReply) {
        _startListening();
      }
    });
    widget.spokenResponseStream?.listen((reply) async {
      _slowTimer?.cancel();
      if (!mounted || reply.text.isEmpty) return;
      setState(() {
        _waitingReply = false;
        if (_history.isNotEmpty) {
          final last = _history.last;
          _history[_history.length - 1] = VoiceHistoryEntry(
            transcript: last.transcript,
            response: reply.text,
            route: last.route,
            senderName: last.senderName,
            pcName: _pcDisplayName,
            timestamp: last.timestamp,
          );
        } else {
          _history.add(
            VoiceHistoryEntry(
              transcript: '',
              response: reply.text,
              route: 'AI_PLANNER',
              senderName: _displayUserName,
              pcName: _pcDisplayName,
              timestamp: DateTime.now(),
            ),
          );
        }
      });
      _scrollToBottom();
      await _saveHistory();
      if (_ttsEnabled) {
        try {
          if (_isHoldingMic) {
            await _stopListening();
          }
          setState(() => _isSpeaking = true);
          await _tts.setLanguage(_selectedLanguage == 'Hindi' ? 'hi-IN' : 'en-IN');
          await _tts.setSpeechRate(_speechRate);
          await _tts.setPitch(_speechPitch);
          await _tts.speak(reply.text);
        } catch (_) {
          if (mounted) setState(() => _isSpeaking = false);
        }
      } else if (_liveMode && _continuousMode && !_isMuted) {
        _startListening();
      }
    });
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _loadHistory() async {
    try {
      final raw = await _btChannel.invokeMethod<String>('loadChatHistory');
      if (raw != null && raw.isNotEmpty && mounted) {
        final list = jsonDecode(raw) as List<dynamic>;
        setState(() {
          _history
            ..clear()
            ..addAll(
              list
                  .whereType<Map>()
                  .map((m) => VoiceHistoryEntry.fromJson(Map<String, dynamic>.from(m))),
            );
        });
        _scrollToBottom();
      }
    } catch (_) {}
  }

  Future<void> _saveHistory() async {
    try {
      final encoded = jsonEncode(_history.reversed.take(80).toList().reversed.map((e) => e.toJson()).toList());
      await _btChannel.invokeMethod('saveChatHistory', {'data': encoded});
    } catch (_) {}
  }

  Future<void> _newChat() async {
    setState(() => _history.clear());
    await _saveHistory();
  }

  Future<void> _refreshBluetooth() async {
    try {
      final res = await _btChannel.invokeMapMethod<String, dynamic>('getDevices');
      if (res != null && mounted) {
        final devs = (res['devices'] as List<dynamic>? ?? [])
            .whereType<Map>()
            .map((e) => Map<String, dynamic>.from(e))
            .toList();
        setState(() {
          _btScoOn = res['scoOn'] == true;
          _btDevices = devs;
        });
      }
    } catch (_) {}
  }

  Future<void> _toggleBtAudio() async {
    final target = !_btScoOn;
    try {
      await _btChannel.invokeMethod('setBluetoothSco', {'enable': target});
      if (mounted) setState(() => _btScoOn = target);
    } catch (_) {}
  }

  Future<void> _openBtSettings() async {
    try {
      await _btChannel.invokeMethod('openBluetoothSettings');
    } catch (_) {}
  }

  Future<void> _initAudio() async {
    try {
      _sttAvailable = await _stt.initialize(
        onStatus: (status) {
          if (!mounted) return;
          if (status == 'notListening' || status == 'done') {
            setState(() => _isHoldingMic = false);
            if (_liveMode && _continuousMode && !_isMuted && !_isSpeaking && !_waitingReply) {
              Future.delayed(const Duration(milliseconds: 350), () {
                if (mounted && _liveMode && !_isMuted && !_isSpeaking && !_waitingReply && !_isHoldingMic) {
                  _startListening();
                }
              });
            }
          }
        },
        onError: (_) {
          if (!mounted) return;
          setState(() => _isHoldingMic = false);
        },
      );
      await _tts.setLanguage(_selectedLanguage == 'Hindi' ? 'hi-IN' : 'en-IN');
      await _tts.setSpeechRate(0.5);
    } catch (_) {
      _sttAvailable = false;
    }
  }

  @override
  void dispose() {
    _slowTimer?.cancel();
    _stt.stop();
    _tts.stop();
    _transcriptController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  String get _sttLocaleId => _selectedLanguage == 'Hindi' ? 'hi_IN' : 'en_IN';

  Future<void> _startListening() async {
    if (_isSpeaking) {
      try {
        await _tts.stop();
      } catch (_) {}
    }
    setState(() {
      _isHoldingMic = true;
      _livePartialText = '';
    });
    if (!_sttAvailable) {
      await _initAudio();
    }
    if (_sttAvailable) {
      try {
        await _stt.listen(
          listenOptions: SpeechListenOptions(
            partialResults: true,
            listenMode: ListenMode.dictation,
            localeId: _sttLocaleId,
            listenFor: const Duration(seconds: 30),
            pauseFor: const Duration(seconds: 2),
          ),
          onResult: (res) {
            if (!mounted) return;
            final words = res.recognizedWords;
            setState(() {
              _livePartialText = words;
              _transcriptController.text = words;
              _transcriptController.selection = TextSelection.fromPosition(
                TextPosition(offset: _transcriptController.text.length),
              );
            });
            if (res.finalResult && words.trim().isNotEmpty) {
              _stopListening();
              _sendTranscript();
            }
          },
        );
      } catch (_) {
        if (mounted) setState(() => _isHoldingMic = false);
      }
    } else if (mounted) {
      setState(() => _isHoldingMic = false);
    }
  }

  Future<void> _stopListening() async {
    setState(() => _isHoldingMic = false);
    if (_sttAvailable) {
      try {
        await _stt.stop();
      } catch (_) {}
    }
  }

  void _toggleMute() {
    setState(() {
      _isMuted = !_isMuted;
      if (_isMuted) {
        _liveMode = false;
      }
    });
    if (_isMuted) {
      _stopListening();
    }
  }

  Future<void> _interruptAndStop() async {
    _slowTimer?.cancel();
    widget.onCancelCommand();
    setState(() {
      _liveMode = false;
      _isSpeaking = false;
      _waitingReply = false;
    });
    await _stopListening();
    try {
      await _tts.stop();
    } catch (_) {}
  }

  void _openVoiceSettings() {
    showModalBottomSheet<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheetState) => Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Voice AI Settings', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
              const SizedBox(height: 10),
              SwitchListTile(
                title: const Text('Continuous Conversation Mode'),
                subtitle: const Text('Auto-listen after AI finishes speaking'),
                value: _continuousMode,
                onChanged: (v) {
                  setState(() => _continuousMode = v);
                  setSheetState(() {});
                },
              ),
              SwitchListTile(
                title: const Text('Spoken Voice Replies (TTS)'),
                value: _ttsEnabled,
                onChanged: (v) {
                  setState(() => _ttsEnabled = v);
                  setSheetState(() {});
                },
              ),
              Text('Speech Rate: ${_speechRate.toStringAsFixed(2)}'),
              Slider(
                value: _speechRate,
                min: 0.3,
                max: 0.9,
                onChanged: (v) {
                  setState(() => _speechRate = v);
                  setSheetState(() {});
                },
              ),
              Text('Voice Pitch: ${_speechPitch.toStringAsFixed(2)}'),
              Slider(
                value: _speechPitch,
                min: 0.7,
                max: 1.3,
                onChanged: (v) {
                  setState(() => _speechPitch = v);
                  setSheetState(() {});
                },
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _toggleLiveVoice() async {
    if (_isMuted) {
      setState(() => _isMuted = false);
    }
    if (_isSpeaking) {
      // Full-duplex barge-in: interrupt AI speech & listen to new command immediately!
      _slowTimer?.cancel();
      widget.onCancelCommand();
      try {
        await _tts.stop();
      } catch (_) {}
      setState(() {
        _isSpeaking = false;
        _waitingReply = false;
        _liveMode = true;
      });
      await _startListening();
      return;
    }
    if (_liveMode || _isHoldingMic) {
      setState(() {
        _liveMode = false;
      });
      await _stopListening();
    } else {
      setState(() => _liveMode = true);
      await _startListening();
    }
  }

  void _sendTranscript() {
    final text = _transcriptController.text.trim();
    if (text.isEmpty) return;
    _slowTimer?.cancel();
    if (widget.onSubmitVoiceOptions != null) {
      widget.onSubmitVoiceOptions!(text, _selectedModel, _selectedLanguage);
    } else {
      widget.onSubmitCommand(text);
    }
    final initialReply = widget.isConnected
        ? 'Thinking...'
        : 'Queued locally (connect to PC to execute).';
    if (!widget.isConnected && _ttsEnabled) {
      try {
        _tts.setLanguage(_selectedLanguage == 'Hindi' ? 'hi-IN' : 'en-IN');
        _tts.speak(initialReply);
      } catch (_) {}
    }
    setState(() {
      _waitingReply = widget.isConnected;
      _livePartialText = '';
      _history.add(
        VoiceHistoryEntry(
          transcript: text,
          response: initialReply,
          route: _classifyPreview(text),
          senderName: _displayUserName,
          pcName: _pcDisplayName,
          timestamp: DateTime.now(),
        ),
      );
      _transcriptController.clear();
    });
    _scrollToBottom();
    _saveHistory();

    if (widget.isConnected) {
      _slowTimer = Timer(const Duration(milliseconds: 2500), () async {
        if (!mounted || !_waitingReply || _history.isEmpty) return;
        const waitMsg = 'Thoda time lag raha hai, please wait...';
        setState(() {
          final last = _history.last;
          if (last.response == 'Thinking...') {
            _history[_history.length - 1] = VoiceHistoryEntry(
              transcript: last.transcript,
              response: waitMsg,
              route: last.route,
              senderName: last.senderName,
              pcName: _pcDisplayName,
              timestamp: last.timestamp,
            );
          }
        });
        if (_ttsEnabled && !_isSpeaking) {
          try {
            await _tts.setLanguage('en-IN');
            await _tts.speak('Thoda time lag raha hai, please wait.');
          } catch (_) {}
        }
      });
    }
  }

  String _classifyPreview(String raw) {
    final lower = raw.toLowerCase();
    if (lower.contains('kholo') ||
        lower.contains('open') ||
        lower.contains('status') ||
        lower.contains('volume')) {
      return 'LOCAL';
    }
    return 'AI_PLANNER';
  }

  String _fmtTime(DateTime dt) {
    final h = dt.hour.toString().padLeft(2, '0');
    final m = dt.minute.toString().padLeft(2, '0');
    return '$h:$m';
  }

  @override
  Widget build(BuildContext context) {
    final connectedBt = _btDevices.where((d) => d['connected'] == true).toList();
    return Material(
      color: Colors.transparent,
      child: Column(
        children: [
        // Top WhatsApp-style Header + Bluetooth Bar
        Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          decoration: BoxDecoration(
            color: MhTheme.elevatedCharcoal,
            border: Border(bottom: BorderSide(color: MhTheme.borderDark)),
          ),
          child: Row(
            children: [
              CircleAvatar(
                radius: 17,
                backgroundColor: widget.isConnected ? const Color(0xFF00A884) : MhTheme.borderDark,
                child: Icon(
                  _isHoldingMic ? Icons.mic : Icons.smart_toy_outlined,
                  size: 18,
                  color: Colors.white,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _pcDisplayName,
                      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                      overflow: TextOverflow.ellipsis,
                    ),
                    Text(
                      _isHoldingMic
                          ? 'Listening ($_selectedLanguage)...'
                          : (_isSpeaking
                              ? 'Speaking...'
                              : (connectedBt.isNotEmpty
                                  ? 'BT: ${connectedBt.first['name']}'
                                  : (widget.isConnected ? 'Online • Voice Ready' : 'Offline • Connect PC'))),
                      style: TextStyle(
                        fontSize: 11,
                        color: _isHoldingMic || widget.isConnected
                            ? const Color(0xFF25D366)
                            : MhTheme.mutedGrey,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ),
              ),
              IconButton(
                tooltip: _isMuted ? 'Unmute Mic' : 'Mute Mic',
                onPressed: _toggleMute,
                icon: Icon(
                  _isMuted ? Icons.mic_off : Icons.mic_none,
                  size: 20,
                  color: _isMuted ? Colors.redAccent : null,
                ),
              ),
              IconButton(
                tooltip: 'Stop / Interrupt AI',
                onPressed: _interruptAndStop,
                icon: const Icon(Icons.stop_circle_outlined, size: 20),
              ),
              IconButton(
                tooltip: 'Voice Settings',
                onPressed: _openVoiceSettings,
                icon: const Icon(Icons.tune, size: 20),
              ),
              IconButton(
                tooltip: _btScoOn ? 'Bluetooth Audio ON' : 'Route to Bluetooth Earbuds/Watch',
                onPressed: _toggleBtAudio,
                icon: Icon(
                  _btScoOn ? Icons.bluetooth_audio : Icons.bluetooth,
                  size: 20,
                  color: _btScoOn || connectedBt.isNotEmpty ? Colors.greenAccent : null,
                ),
              ),
              IconButton(
                tooltip: 'New Chat',
                onPressed: _newChat,
                icon: const Icon(Icons.add_comment_outlined, size: 20),
              ),
            ],
          ),
        ),

        // Compact 3D Animated Voice Orb Bar (Listening / Thinking / Speaking)
        GestureDetector(
          onTap: _toggleLiveVoice,
          child: Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
            decoration: BoxDecoration(
              color: MhTheme.charcoalSurface,
              border: Border(bottom: BorderSide(color: MhTheme.borderDark)),
            ),
            child: Row(
              children: [
                AnimatedContainer(
                  duration: const Duration(milliseconds: 240),
                  width: _isHoldingMic || _isSpeaking ? 44 : 38,
                  height: _isHoldingMic || _isSpeaking ? 44 : 38,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: RadialGradient(
                      center: const Alignment(-0.25, -0.25),
                      colors: _isHoldingMic
                          ? [const Color(0xFF6EE7B7), const Color(0xFF059669)]
                          : (_waitingReply
                              ? [const Color(0xFF93C5FD), const Color(0xFF1D4ED8)]
                              : (_isSpeaking
                                  ? [const Color(0xFF67E8F9), const Color(0xFF6D28D9)]
                                  : [const Color(0xFF94A3B8), const Color(0xFF1E293B)])),
                    ),
                    boxShadow: (_isHoldingMic || _isSpeaking || _waitingReply || _liveMode)
                        ? [
                            BoxShadow(
                              color: (_isHoldingMic
                                      ? const Color(0xFF34D399)
                                      : (_isSpeaking ? const Color(0xFF38BDF8) : const Color(0xFF60A5FA)))
                                  .withValues(alpha: 0.45),
                              blurRadius: 14,
                              spreadRadius: 2,
                            ),
                          ]
                        : null,
                  ),
                  child: Icon(
                    _isSpeaking
                        ? Icons.graphic_eq
                        : (_waitingReply ? Icons.psychology : (_isMuted ? Icons.mic_off : Icons.mic)),
                    color: Colors.white,
                    size: 20,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    _isMuted
                        ? 'Mic Muted • Tap Mute icon to unmute'
                        : (_isHoldingMic
                            ? 'Listening ($_selectedLanguage)... Speak naturally'
                            : (_waitingReply
                                ? 'Thinking & executing on $_pcDisplayName...'
                                : (_isSpeaking
                                    ? 'Speaking... Tap Orb anytime to interrupt'
                                    : (_liveMode
                                        ? 'Live Voice Active • Tap Orb to stop'
                                        : 'Tap 3D Voice Orb for Live Voice Chat')))),
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                ),
                IconButton(
                  tooltip: 'Bluetooth Settings',
                  onPressed: _openBtSettings,
                  icon: const Icon(Icons.settings_bluetooth, size: 18),
                ),
              ],
            ),
          ),
        ),

        // WhatsApp-style Chat Messages Area
        Expanded(
          child: _history.isEmpty
              ? ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    MhSurfaceCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            'Great choice! Your smart AI voice assistant is ready to help you.',
                            style: TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 14,
                              color: Colors.lightBlueAccent,
                            ),
                          ),
                          const SizedBox(height: 8),
                          const Text(
                            'How to use Voice Chat:\n'
                            '1. Connect your smartwatch, earbuds, headphones, or phone mic.\n'
                            '2. Select your Primary Model and Language (Hindi, English, or Hinglish) below beside the mic.\n'
                            '3. Tap the button below or the Mic to speak — what you say types live below, AI executes on your paired PC, and replies in Indian voice.',
                            style: TextStyle(fontSize: 12, color: MhTheme.mutedGrey, height: 1.45),
                          ),
                          const SizedBox(height: 12),
                          SizedBox(
                            width: double.infinity,
                            child: FilledButton.icon(
                              onPressed: _toggleLiveVoice,
                              icon: const Icon(Icons.mic),
                              label: const Text("Let's operate your device through voice"),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                )
              : ListView.builder(
                  controller: _scrollController,
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                  itemCount: _history.length + (_livePartialText.isNotEmpty ? 1 : 0),
                  itemBuilder: (context, index) {
                    if (index == _history.length && _livePartialText.isNotEmpty) {
                      return Align(
                        alignment: Alignment.centerRight,
                        child: Container(
                          margin: const EdgeInsets.only(bottom: 8, left: 48),
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                          decoration: BoxDecoration(
                            color: const Color(0xFF005C4B).withValues(alpha: 0.7),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Text(
                            '$_displayUserName (speaking): $_livePartialText...',
                            style: const TextStyle(color: Colors.white70, fontStyle: FontStyle.italic, fontSize: 13),
                          ),
                        ),
                      );
                    }
                    final item = _history[index];
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (item.transcript.isNotEmpty)
                          Align(
                            alignment: Alignment.centerRight,
                            child: Container(
                              margin: const EdgeInsets.only(bottom: 6, left: 48),
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                              decoration: const BoxDecoration(
                                color: Color(0xFF005C4B),
                                borderRadius: BorderRadius.only(
                                  topLeft: Radius.circular(12),
                                  topRight: Radius.circular(2),
                                  bottomLeft: Radius.circular(12),
                                  bottomRight: Radius.circular(12),
                                ),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.end,
                                children: [
                                  Text(
                                    item.senderName,
                                    style: const TextStyle(
                                      fontSize: 11,
                                      fontWeight: FontWeight.w700,
                                      color: Color(0xFFA7F3D0),
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    item.transcript,
                                    style: const TextStyle(color: Colors.white, fontSize: 14),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    '${_fmtTime(item.timestamp)} ✓✓',
                                    style: const TextStyle(fontSize: 10, color: Colors.white70),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        if (item.response.isNotEmpty)
                          Align(
                            alignment: Alignment.centerLeft,
                            child: Container(
                              margin: const EdgeInsets.only(bottom: 10, right: 48),
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                              decoration: const BoxDecoration(
                                color: Color(0xFF1F2C34),
                                borderRadius: BorderRadius.only(
                                  topLeft: Radius.circular(2),
                                  topRight: Radius.circular(12),
                                  bottomLeft: Radius.circular(12),
                                  bottomRight: Radius.circular(12),
                                ),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    item.pcName,
                                    style: const TextStyle(
                                      fontSize: 11,
                                      fontWeight: FontWeight.w700,
                                      color: Colors.lightBlueAccent,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    item.response,
                                    style: const TextStyle(color: Colors.white, fontSize: 14),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    _fmtTime(item.timestamp),
                                    style: const TextStyle(fontSize: 10, color: Colors.white60),
                                  ),
                                ],
                              ),
                            ),
                          ),
                      ],
                    );
                  },
                ),
        ),

        // Bottom WhatsApp-style Bar: Model & Language dropdowns beside Mic + Text Box
        Container(
          padding: const EdgeInsets.fromLTRB(10, 6, 10, 10),
          decoration: BoxDecoration(
            color: MhTheme.elevatedCharcoal,
            border: Border(top: BorderSide(color: MhTheme.borderDark)),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  Expanded(
                    flex: 3,
                    child: DropdownButtonFormField<String>(
                      initialValue: _selectedModel,
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'Primary Model',
                        isDense: true,
                        contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      ),
                      items: _models
                          .map((m) => DropdownMenuItem(
                                value: m,
                                child: Text(m, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 11)),
                              ))
                          .toList(),
                      onChanged: (v) {
                        if (v != null) setState(() => _selectedModel = v);
                      },
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    flex: 2,
                    child: DropdownButtonFormField<String>(
                      initialValue: _selectedLanguage,
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'Language',
                        isDense: true,
                        contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      ),
                      items: _languages
                          .map((l) => DropdownMenuItem(
                                value: l,
                                child: Text(l, style: const TextStyle(fontSize: 11)),
                              ))
                          .toList(),
                      onChanged: (v) {
                        if (v != null) {
                          setState(() => _selectedLanguage = v);
                          _tts.setLanguage(v == 'Hindi' ? 'hi-IN' : 'en-IN');
                        }
                      },
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _transcriptController,
                      minLines: 1,
                      maxLines: 3,
                      decoration: InputDecoration(
                        hintText: _isHoldingMic
                            ? 'Listening... speaking will type here'
                            : 'Message or tap Mic...',
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(24)),
                      ),
                      onSubmitted: (_) => _sendTranscript(),
                    ),
                  ),
                  const SizedBox(width: 6),
                  GestureDetector(
                    onTap: _toggleLiveVoice,
                    onLongPressStart: (_) => _startListening(),
                    onLongPressEnd: (_) => _stopListening(),
                    child: CircleAvatar(
                      radius: 22,
                      backgroundColor: (_isHoldingMic || _liveMode)
                          ? const Color(0xFF25D366)
                          : const Color(0xFF00A884),
                      child: Icon(
                        _isSpeaking
                            ? Icons.graphic_eq
                            : (_isHoldingMic ? Icons.mic : Icons.mic_none),
                        color: Colors.white,
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  CircleAvatar(
                    radius: 22,
                    backgroundColor: Colors.blueAccent,
                    child: IconButton(
                      icon: const Icon(Icons.send, color: Colors.white, size: 19),
                      onPressed: _sendTranscript,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
      ),
    );
  }
}
