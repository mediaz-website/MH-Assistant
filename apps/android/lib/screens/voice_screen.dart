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
  static const String _fixedModel = 'gemini-3.5-flash-lite';
  static const String _autoLanguage = 'Auto';

  bool _isHoldingMic = false;
  bool _liveMode = false;
  bool _alwaysMicOn = false;
  bool _isSpeaking = false;
  bool _isMuted = false;
  bool _continuousMode = true;
  bool _ttsEnabled = true;
  bool _sttAvailable = false;
  String _micSource = 'phone';
  String _micDeviceName = 'Phone Mic';
  bool _waitingReply = false;
  bool _pendingApproval = false;
  double _speechRate = 0.48;
  double _speechPitch = 1.05;
  String _livePartialText = '';
  String _accumulatedSpeech = '';
  DateTime? _lastAutoSentAt;

  String _detectReplyLocale(String text) {
    return RegExp(r'[\u0900-\u097F]').hasMatch(text) ? 'hi-IN' : 'en-IN';
  }
  late String _displayUserName;

  final _transcriptController = TextEditingController();
  final _scrollController = ScrollController();
  final List<VoiceHistoryEntry> _history = [];
  List<Map<String, dynamic>> _chatSessions = [];
  String _activeSessionId = 'chat-${DateTime.now().millisecondsSinceEpoch}';
  final SpeechToText _stt = SpeechToText();
  final FlutterTts _tts = FlutterTts();
  Timer? _silenceSendTimer;
  Timer? _micSourceTimer;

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
    _refreshMicSource();
    _micSourceTimer = Timer.periodic(const Duration(seconds: 4), (_) => _refreshMicSource());
    _tts.setCompletionHandler(() {
      if (!mounted) return;
      setState(() => _isSpeaking = false);
      if ((_liveMode || _alwaysMicOn) && _continuousMode && !_isMuted && !_waitingReply) {
        _startListening();
      }
    });
    widget.spokenResponseStream?.listen((reply) async {
      if (!mounted || reply.text.isEmpty) return;
      setState(() {
        _waitingReply = false;
        final lower = reply.text.toLowerCase();
        _pendingApproval = lower.contains('haan approve') || lower.contains('risky action');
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
          await _tts.setLanguage(_detectReplyLocale(reply.text));
          await _tts.setSpeechRate(_speechRate);
          await _tts.setPitch(_speechPitch);
          await _tts.speak(reply.text);
        } catch (_) {
          if (mounted) setState(() => _isSpeaking = false);
        }
      } else if ((_liveMode || _alwaysMicOn) && _continuousMode && !_isMuted) {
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
        final decoded = jsonDecode(raw);
        if (decoded is Map<String, dynamic>) {
          final rawSessions = (decoded['sessions'] as List<dynamic>?) ?? [];
          _chatSessions = rawSessions
              .whereType<Map>()
              .map((m) => Map<String, dynamic>.from(m))
              .toList();
          final activeId = (decoded['activeId'] ?? '').toString();
          if (activeId.isNotEmpty) _activeSessionId = activeId;
          final current = _chatSessions.firstWhere(
            (s) => s['id'] == _activeSessionId,
            orElse: () => _chatSessions.isNotEmpty ? _chatSessions.first : {},
          );
          final msgs = (current['messages'] as List<dynamic>?) ?? [];
          setState(() {
            _history
              ..clear()
              ..addAll(msgs
                  .whereType<Map>()
                  .map((m) => VoiceHistoryEntry.fromJson(Map<String, dynamic>.from(m))));
          });
          _scrollToBottom();
        } else if (decoded is List) {
          setState(() {
            _history
              ..clear()
              ..addAll(
                decoded
                    .whereType<Map>()
                    .map((m) => VoiceHistoryEntry.fromJson(Map<String, dynamic>.from(m))),
              );
          });
          _scrollToBottom();
        }
      }
    } catch (_) {}
  }

  Future<void> _saveHistory() async {
    try {
      if (_history.isNotEmpty) {
        final firstMsg = _history.first.transcript.isNotEmpty
            ? _history.first.transcript
            : _history.first.response;
        final title = firstMsg.length > 38 ? '${firstMsg.substring(0, 38)}…' : firstMsg;
        final sessionObj = {
          'id': _activeSessionId,
          'title': title.isEmpty ? 'Chat' : title,
          'updatedAt': DateTime.now().toIso8601String(),
          'messages': _history.reversed.take(80).toList().reversed.map((e) => e.toJson()).toList(),
        };
        _chatSessions.removeWhere((s) => s['id'] == _activeSessionId);
        _chatSessions.insert(0, sessionObj);
        if (_chatSessions.length > 40) {
          _chatSessions = _chatSessions.sublist(0, 40);
        }
      }
      final encoded = jsonEncode({
        'activeId': _activeSessionId,
        'sessions': _chatSessions,
      });
      await _btChannel.invokeMethod('saveChatHistory', {'data': encoded});
    } catch (_) {}
  }

  Future<void> _newChat() async {
    await _saveHistory();
    setState(() {
      _activeSessionId = 'chat-${DateTime.now().millisecondsSinceEpoch}';
      _history.clear();
    });
    await _saveHistory();
  }

  void _openPreviousChats() {
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: const Color(0xFF141418),
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheetState) => SafeArea(
          child: SizedBox(
            height: MediaQuery.of(ctx).size.height * 0.6,
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 14, 12, 8),
                  child: Row(
                    children: [
                      const Icon(Icons.history, size: 20, color: Colors.white),
                      const SizedBox(width: 8),
                      const Expanded(
                        child: Text(
                          'Previous Chats',
                          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: Colors.white),
                        ),
                      ),
                      TextButton.icon(
                        onPressed: () {
                          Navigator.of(ctx).pop();
                          _newChat();
                        },
                        icon: const Icon(Icons.add, size: 18),
                        label: const Text('New Chat'),
                      ),
                    ],
                  ),
                ),
                Expanded(
                  child: _chatSessions.isEmpty
                      ? const Center(
                          child: Text(
                            'No previous chats saved yet.',
                            style: TextStyle(color: MhTheme.mutedGrey),
                          ),
                        )
                      : ListView.builder(
                          itemCount: _chatSessions.length,
                          itemBuilder: (_, idx) {
                            final s = _chatSessions[idx];
                            final sid = (s['id'] ?? '').toString();
                            final title = (s['title'] ?? 'Chat').toString();
                            final isCurrent = sid == _activeSessionId;
                            return ListTile(
                              leading: Icon(
                                Icons.chat_bubble_outline,
                                color: isCurrent ? const Color(0xFF3B82F6) : Colors.white70,
                              ),
                              title: Text(
                                title,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(color: Colors.white),
                              ),
                              trailing: IconButton(
                                icon: const Icon(Icons.delete_outline, color: Colors.redAccent, size: 20),
                                onPressed: () async {
                                  _chatSessions.removeAt(idx);
                                  if (isCurrent) _history.clear();
                                  setSheetState(() {});
                                  setState(() {});
                                  await _saveHistory();
                                },
                              ),
                              onTap: () {
                                final msgs = (s['messages'] as List<dynamic>?) ?? [];
                                setState(() {
                                  _activeSessionId = sid;
                                  _history
                                    ..clear()
                                    ..addAll(msgs.whereType<Map>().map(
                                          (m) => VoiceHistoryEntry.fromJson(Map<String, dynamic>.from(m)),
                                        ));
                                });
                                Navigator.of(ctx).pop();
                                _scrollToBottom();
                              },
                            );
                          },
                        ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  void _openHowToUse() {
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF141418),
        title: const Text(
          'How to Use MH Assistant',
          style: TextStyle(color: Colors.white, fontWeight: FontWeight.w700),
        ),
        content: const SingleChildScrollView(
          child: Text(
            'ENGLISH:\n'
            '1. Pair PC: Open Devices tab, tap Pair PC & scan QR or enter 6-digit code.\n'
            '2. Voice / Siya: Tap the 3D Voice Orb or say "Hello Siya" — speak in Hindi, Hinglish, or English to run tasks on your PC immediately.\n'
            '3. Remote & Files: Use Remote tab to view/scroll PC screen, Send File, or Receive File.\n\n'
            'हिंदी / HINGLISH:\n'
            '1. PC Pair Karein: Devices tab mein Pair PC dabakar QR scan karein ya 6-digit code daalein.\n'
            '2. Voice / Siya: 3D Voice Orb dabayein ya "Hello Siya" bolein — Hindi, Hinglish ya English mein command dein, PC par kaam turant hoga.\n'
            '3. Remote & Files: Remote tab se PC screen dekhein, scroll karein, aur Send/Receive File karein.',
            style: TextStyle(color: Color(0xFFE2E8F0), fontSize: 13, height: 1.45),
          ),
        ),
        actions: [
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('Got it'),
          ),
        ],
      ),
    );
  }

  Future<void> _refreshMicSource() async {
    try {
      final res = await _btChannel.invokeMapMethod<String, dynamic>('getMicSource');
      if (res != null && mounted) {
        setState(() {
          _micSource = (res['source'] ?? 'phone').toString();
          _micDeviceName = (res['deviceName'] ?? 'Phone Mic').toString();
        });
      }
    } catch (_) {}
  }

  void _toggleAlwaysMic() {
    setState(() {
      _alwaysMicOn = !_alwaysMicOn;
      if (_alwaysMicOn) {
        _isMuted = false;
        _liveMode = true;
      } else {
        _liveMode = false;
      }
    });
    if (_alwaysMicOn) {
      _startListening();
    } else {
      _silenceSendTimer?.cancel();
      _stopListening();
    }
  }

  Future<void> _initAudio() async {
    try {
      _sttAvailable = await _stt.initialize(
        onStatus: (status) {
          if (!mounted) return;
          if (status == 'notListening' || status == 'done') {
            setState(() => _isHoldingMic = false);
            if ((_liveMode || _alwaysMicOn) && !_isMuted && !_isSpeaking) {
              Future.delayed(const Duration(milliseconds: 250), () {
                if (mounted && (_liveMode || _alwaysMicOn) && !_isMuted && !_isSpeaking && !_isHoldingMic) {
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
      await _applyNaturalTtsVoice();
    } catch (_) {
      _sttAvailable = false;
    }
  }

  Future<void> _applyNaturalTtsVoice() async {
    try {
      const targetLang = 'en-IN';
      await _tts.setLanguage(targetLang);
      await _tts.setSpeechRate(_speechRate);
      await _tts.setPitch(_speechPitch);
      final rawVoices = await _tts.getVoices;
      if (rawVoices is List) {
        final voices = rawVoices.whereType<Map>().toList();
        const langPrefix = 'en';
        final preferred = voices.firstWhere(
          (v) {
            final loc = (v['locale'] ?? '').toString().toLowerCase();
            final name = (v['name'] ?? '').toString().toLowerCase();
            return loc.startsWith(langPrefix) &&
                loc.contains('in') &&
                (name.contains('network') || name.contains('wavenet') || name.contains('neural'));
          },
          orElse: () => voices.firstWhere(
            (v) {
              final loc = (v['locale'] ?? '').toString().toLowerCase();
              return loc.startsWith(langPrefix) && loc.contains('in');
            },
            orElse: () => <dynamic, dynamic>{},
          ),
        );
        if (preferred.isNotEmpty && preferred['name'] != null && preferred['locale'] != null) {
          await _tts.setVoice({
            'name': preferred['name'].toString(),
            'locale': preferred['locale'].toString(),
          });
        }
      }
    } catch (_) {}
  }

  @override
  void dispose() {
    _silenceSendTimer?.cancel();
    _micSourceTimer?.cancel();
    _stt.stop();
    _tts.stop();
    _transcriptController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  String get _sttLocaleId => 'en_IN';

  void _scheduleAutoSendAfterSilence({bool isFinal = false}) {
    _silenceSendTimer?.cancel();
    _silenceSendTimer = Timer(Duration(milliseconds: isFinal ? 150 : 2000), () {
      if (!mounted) return;
      final text = _transcriptController.text.trim();
      if (text.isNotEmpty) {
        _sendTranscript(fromAutoSilence: true);
      }
    });
  }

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
            listenFor: const Duration(minutes: 5),
            pauseFor: const Duration(seconds: 10),
          ),
          onResult: (res) {
            if (!mounted) return;
            final words = res.recognizedWords.trim();
            if (words.isEmpty) return;
            final combined = _accumulatedSpeech.isEmpty ? words : '$_accumulatedSpeech $words';
            setState(() {
              _livePartialText = combined;
              _transcriptController.text = combined;
              _transcriptController.selection = TextSelection.fromPosition(
                TextPosition(offset: _transcriptController.text.length),
              );
            });
            if (res.finalResult) {
              _accumulatedSpeech = combined;
            }
            // Send quickly (1.2s) once STT finalizes, or after 3s silence mid-sentence.
            _scheduleAutoSendAfterSilence(isFinal: res.finalResult);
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
        _alwaysMicOn = false;
      }
    });
    if (_isMuted) {
      _silenceSendTimer?.cancel();
      _stopListening();
    }
  }

  Future<void> _interruptAndStop() async {
    _silenceSendTimer?.cancel();
    widget.onCancelCommand();
    setState(() {
      _liveMode = false;
      _alwaysMicOn = false;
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
      _silenceSendTimer?.cancel();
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

  Future<void> _sendTranscript({bool fromAutoSilence = false}) async {
    _silenceSendTimer?.cancel();
    final text = _transcriptController.text.trim();
    _accumulatedSpeech = '';
    if (text.isEmpty) return;

    final now = DateTime.now();
    final canAppendToLast = fromAutoSilence &&
        _lastAutoSentAt != null &&
        now.difference(_lastAutoSentAt!).inSeconds <= 10 &&
        _history.isNotEmpty &&
        _history.last.transcript.isNotEmpty;

    final finalText = canAppendToLast ? '${_history.last.transcript} $text' : text;
    if (fromAutoSilence) {
      _lastAutoSentAt = now;
    } else {
      _lastAutoSentAt = null;
    }

    // Strip leading "hello siya" / "siya" if spoken directly into the active mic.
    final strippedText = finalText
        .replaceFirst(RegExp(r'^(hello\s+siya|hello\s+sia|siya|sia|हेलो\s+सिया|सिया)\b[\s,]*', caseSensitive: false), '')
        .trim();
    final cmdText = strippedText.isNotEmpty ? strippedText : finalText;

    if (widget.onSubmitVoiceOptions != null) {
      widget.onSubmitVoiceOptions!(cmdText, _fixedModel, _autoLanguage);
    } else {
      widget.onSubmitCommand(cmdText);
    }
    final initialReply = widget.isConnected
        ? 'Working on PC...'
        : 'PC connected nahi hai.';
    if (!widget.isConnected && _ttsEnabled) {
      try {
        _tts.setLanguage(_detectReplyLocale(initialReply));
        _tts.speak(initialReply);
      } catch (_) {}
    }
    setState(() {
      _waitingReply = widget.isConnected;
      _livePartialText = '';
      if (canAppendToLast) {
        final last = _history.last;
        _history[_history.length - 1] = VoiceHistoryEntry(
          transcript: finalText,
          response: initialReply,
          route: _classifyPreview(finalText),
          senderName: _displayUserName,
          pcName: _pcDisplayName,
          timestamp: now,
        );
      } else {
        _history.add(
          VoiceHistoryEntry(
            transcript: finalText,
            response: initialReply,
            route: _classifyPreview(finalText),
            senderName: _displayUserName,
            pcName: _pcDisplayName,
            timestamp: now,
          ),
        );
      }
      _transcriptController.clear();
    });
    _scrollToBottom();
    _saveHistory();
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
    final isBtMic = _micSource == 'bluetooth';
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
                          ? 'Listening...'
                          : (_isSpeaking
                              ? 'Speaking...'
                              : (_alwaysMicOn
                                  ? 'Always Mic ON • Auto-send after 3s'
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
              Tooltip(
                message: isBtMic ? 'Recording via $_micDeviceName' : 'Recording via Phone Mic',
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4),
                  child: Icon(
                    isBtMic ? Icons.bluetooth_audio : Icons.phone_android,
                    size: 18,
                    color: isBtMic ? const Color(0xFF38BDF8) : MhTheme.mutedGrey,
                  ),
                ),
              ),
              IconButton(
                tooltip: _alwaysMicOn ? 'Always Mic: ON (Tap to turn OFF)' : 'Always Mic: OFF (Tap to turn ON)',
                onPressed: _toggleAlwaysMic,
                icon: Icon(
                  _alwaysMicOn ? Icons.mic : Icons.mic_none,
                  size: 20,
                  color: _alwaysMicOn ? const Color(0xFF25D366) : (_isMuted ? Colors.redAccent : null),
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
                tooltip: 'Previous Chats',
                onPressed: _openPreviousChats,
                icon: const Icon(Icons.history, size: 20),
              ),
              IconButton(
                tooltip: 'How to Use',
                onPressed: _openHowToUse,
                icon: const Icon(Icons.help_outline, size: 20),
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
                        ? 'Mic Muted • Tap Always Mic to turn ON'
                        : (_isHoldingMic
                            ? 'Listening... Auto-sends 3s after you stop'
                            : (_waitingReply
                                ? 'Working on $_pcDisplayName...'
                                : (_isSpeaking
                                    ? 'Speaking... Tap Orb anytime to interrupt'
                                    : (_alwaysMicOn
                                        ? 'Always Mic ON • Speak anytime'
                                        : 'Tap 3D Voice Orb or Always Mic')))),
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                ),
                TextButton.icon(
                  onPressed: _toggleAlwaysMic,
                  icon: Icon(
                    _alwaysMicOn ? Icons.mic : Icons.mic_off,
                    size: 16,
                    color: _alwaysMicOn ? const Color(0xFF25D366) : MhTheme.mutedGrey,
                  ),
                  label: Text(
                    _alwaysMicOn ? 'Mic ON' : 'Mic OFF',
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w700,
                      color: _alwaysMicOn ? const Color(0xFF25D366) : MhTheme.mutedGrey,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),

        // WhatsApp-style Chat Messages Area
        Expanded(
          child: _history.isEmpty
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          Icons.mic_rounded,
                          size: 48,
                          color: Colors.white.withValues(alpha: 0.25),
                        ),
                        const SizedBox(height: 12),
                        const Text(
                          'Tap Voice Orb or type below to start',
                          style: TextStyle(color: MhTheme.mutedGrey, fontSize: 13),
                        ),
                        const SizedBox(height: 14),
                        OutlinedButton.icon(
                          onPressed: _openHowToUse,
                          icon: const Icon(Icons.help_outline, size: 18),
                          label: const Text('How to Use (Hindi / English)'),
                        ),
                      ],
                    ),
                  ),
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

        if (_pendingApproval)
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            color: const Color(0xFF2D1B1E),
            child: Row(
              children: [
                const Icon(Icons.shield_outlined, color: Color(0xFFFBBF24), size: 18),
                const SizedBox(width: 8),
                const Expanded(
                  child: Text(
                    'Approval Required — Bolen ya tap karein:',
                    style: TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                ),
                TextButton(
                  onPressed: () {
                    setState(() => _pendingApproval = false);
                    _transcriptController.text = 'haan approve';
                    _sendTranscript();
                  },
                  child: const Text('Approve', style: TextStyle(color: Color(0xFF34D399))),
                ),
                TextButton(
                  onPressed: () {
                    setState(() => _pendingApproval = false);
                    _transcriptController.text = 'nahi cancel';
                    _sendTranscript();
                  },
                  child: const Text('Cancel', style: TextStyle(color: Color(0xFFF87171))),
                ),
              ],
            ),
          ),

        // Bottom WhatsApp-style Bar: Mic + Text Box (auto language & single fast Gemini model)
        Container(
          padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
          decoration: BoxDecoration(
            color: MhTheme.elevatedCharcoal,
            border: Border(top: BorderSide(color: MhTheme.borderDark)),
          ),
          child: Row(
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
        ),
      ],
      ),
    );
  }
}
