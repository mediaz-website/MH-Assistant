import 'package:material_ui/material_ui.dart';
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

/// Phase 5: Push-to-Talk voice command screen with live transcript,
/// correction option, mic privacy indicator, command history, and cancel.
class VoiceScreen extends StatefulWidget {
  final bool isConnected;
  final ValueChanged<String> onSubmitCommand;
  final VoidCallback onCancelCommand;

  const VoiceScreen({
    super.key,
    required this.isConnected,
    required this.onSubmitCommand,
    required this.onCancelCommand,
  });

  @override
  State<VoiceScreen> createState() => _VoiceScreenState();
}

class _VoiceScreenState extends State<VoiceScreen> {
  bool _isHoldingMic = false;
  final _transcriptController = TextEditingController();
  final List<VoiceHistoryEntry> _history = [];

  @override
  void dispose() {
    _transcriptController.dispose();
    super.dispose();
  }

  void _sendTranscript() {
    final text = _transcriptController.text.trim();
    if (text.isEmpty) return;
    widget.onSubmitCommand(text);
    setState(() {
      _history.insert(
        0,
        VoiceHistoryEntry(
          transcript: text,
          response: widget.isConnected
              ? 'Sent to Windows agent for execution.'
              : 'Queued locally (connect to PC to execute).',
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
            ],
          ),
        ),
        const SizedBox(height: 16),
        Center(
          child: GestureDetector(
            onLongPressStart: (_) => setState(() => _isHoldingMic = true),
            onLongPressEnd: (_) => setState(() => _isHoldingMic = false),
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
