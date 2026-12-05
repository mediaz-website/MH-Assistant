import 'package:flutter_tts/flutter_tts.dart';
import 'package:material_ui/material_ui.dart';
import 'package:speech_to_text/speech_to_text.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';

class VoiceHistoryEntry {
  final String transcript;
  final String response;
  final String route;
  final DateTime timestamp;

  const VoiceHistoryEntry({
    required this.transcript,
    required this.response,
    required this.route,
    required this.timestamp,
  });
}

/// Phase 5: Push-to-Talk voice command screen with live STT, TTS reply,
/// correction option, mic privacy indicator, command history, and cancel.
class VoiceScreen extends StatefulWidget {
  final bool isConnected;
  final Stream<VoiceReply>? spokenResponseStream;
  final ValueChanged<String> onSubmitCommand;
  final VoidCallback onCancelCommand;

  const VoiceScreen({
    super.key,
    required this.isConnected,
    this.spokenResponseStream,
    required this.onSubmitCommand,
    required this.onCancelCommand,
  });

  @override
  State<VoiceScreen> createState() => _VoiceScreenState();
}

class _VoiceScreenState extends State<VoiceScreen> {
  bool _isHoldingMic = false;
  bool _ttsEnabled = true;
  bool _sttAvailable = false;
  final _transcriptController = TextEditingController();
  final List<VoiceHistoryEntry> _history = [];
  final SpeechToText _stt = SpeechToText();
  final FlutterTts _tts = FlutterTts();

  @override
  void initState() {
    super.initState();
    _initAudio();
    widget.spokenResponseStream?.listen((reply) async {
      if (_ttsEnabled && reply.text.isNotEmpty) {
        try {
          await _tts.setLanguage(reply.lang);
          await _tts.setSpeechRate(0.5);
          await _tts.speak(reply.text);
        } catch (_) {}
      }
    });
  }

  Future<void> _initAudio() async {
    try {
      _sttAvailable = await _stt.initialize();
      await _tts.setLanguage('en-IN');
      await _tts.setSpeechRate(0.5);
    } catch (_) {
      _sttAvailable = false;
    }
  }

  @override
  void dispose() {
    _stt.stop();
    _tts.stop();
    _transcriptController.dispose();
    super.dispose();
  }

  Future<void> _startListening() async {
    setState(() => _isHoldingMic = true);
    if (!_sttAvailable) {
      await _initAudio();
    }
    if (_sttAvailable) {
      try {
        await _stt.listen(
          listenOptions: SpeechListenOptions(localeId: 'en_IN'),
          onResult: (res) {
            if (mounted) {
              setState(() {
                _transcriptController.text = res.recognizedWords;
              });
            }
          },
        );
      } catch (_) {}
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

  void _sendTranscript() {
    final text = _transcriptController.text.trim();
    if (text.isEmpty) return;
    widget.onSubmitCommand(text);
    final reply = widget.isConnected
        ? 'Sent to Windows agent for execution.'
        : 'Queued locally (connect to PC to execute).';
    if (_ttsEnabled) {
      try {
        _tts.speak(reply);
      } catch (_) {}
    }
    setState(() {
      _history.insert(
        0,
        VoiceHistoryEntry(
          transcript: text,
          response: reply,
          route: _classifyPreview(text),
          timestamp: DateTime.now(),
        ),
      );
      _transcriptController.clear();
    });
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

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        MhSurfaceCard(
          child: Row(
            children: [
              Icon(
                _isHoldingMic ? Icons.mic : Icons.mic_off,
                color: _isHoldingMic ? Colors.white : MhTheme.mutedGrey,
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  _isHoldingMic
                      ? 'Mic Active (Push-to-Talk Held)'
                      : 'Mic Off • Audio captured only while holding Push-to-Talk',
                  style: Theme.of(context).textTheme.bodyMedium,
                ),
              ),
              IconButton(
                tooltip: 'Toggle Spoken Reply',
                onPressed: () => setState(() => _ttsEnabled = !_ttsEnabled),
                icon: Icon(
                  _ttsEnabled ? Icons.volume_up_outlined : Icons.volume_off,
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        Center(
          child: GestureDetector(
            onLongPressStart: (_) => _startListening(),
            onLongPressEnd: (_) => _stopListening(),
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 150),
              width: 132,
              height: 132,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: _isHoldingMic ? Colors.white : MhTheme.elevatedCharcoal,
                border: Border.all(
                  color: _isHoldingMic ? Colors.white : MhTheme.borderDark,
                  width: 2,
                ),
              ),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Icon(
                    Icons.mic,
                    size: 40,
                    color: _isHoldingMic ? Colors.black : Colors.white,
                  ),
                  const SizedBox(height: 6),
                  Text(
                    _isHoldingMic ? 'LISTENING' : 'HOLD TO TALK',
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w700,
                      color: _isHoldingMic ? Colors.black : Colors.white,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        const SizedBox(height: 16),
        MhSurfaceCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Live Transcript / Correction',
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              TextField(
                controller: _transcriptController,
                decoration: const InputDecoration(
                  hintText: 'e.g. "Notepad kholo" or "System status batao"',
                ),
                onSubmitted: (_) => _sendTranscript(),
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: _sendTranscript,
                      icon: const Icon(Icons.send),
                      label: const Text('Run Command'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    onPressed: widget.onCancelCommand,
                    icon: const Icon(Icons.stop_circle_outlined),
                    label: const Text('Stop'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        Text(
          'COMMAND HISTORY (${_history.length})',
          style: Theme.of(context).textTheme.labelMedium?.copyWith(
                letterSpacing: 1.2,
                color: MhTheme.mutedGrey,
                fontWeight: FontWeight.w700,
              ),
        ),
        const SizedBox(height: 8),
        if (_history.isEmpty)
          const MhSurfaceCard(
            child: Text(
              'No voice commands yet.',
              style: TextStyle(color: MhTheme.mutedGrey),
            ),
          )
        else
          ..._history.map(
            (item) => Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: MhSurfaceCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Expanded(
                          child: Text(
                            '"${item.transcript}"',
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                        ),
                        Chip(label: Text(item.route)),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      item.response,
                      style: const TextStyle(color: MhTheme.mutedGrey),
                    ),
                  ],
                ),
              ),
            ),
          ),
      ],
    );
  }
}
