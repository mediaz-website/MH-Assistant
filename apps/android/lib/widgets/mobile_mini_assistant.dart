import 'dart:async';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'mh_robot_3d.dart';

/// Floating Mobile Mini Assistant:
/// - Minimized: pure 3D Robot (draggable, no background box, drag never expands).
/// - Tap Robot: expands compact chat box to send commands to paired Laptop Assistant.
/// - Double-Tap Robot: toggles Dark/Light theme.
class MobileMiniAssistant extends StatefulWidget {
  final bool darkMode;
  final bool isConnected;
  final ValueChanged<String> onSendCommand;
  final Stream<String>? aiReplies;
  final VoidCallback? onToggleTheme;

  const MobileMiniAssistant({
    super.key,
    required this.darkMode,
    required this.isConnected,
    required this.onSendCommand,
    this.aiReplies,
    this.onToggleTheme,
  });

  @override
  State<MobileMiniAssistant> createState() => _MobileMiniAssistantState();
}

class _MobileMiniAssistantState extends State<MobileMiniAssistant> {
  bool _expanded = false;
  Offset _pos = const Offset(16, 120);
  final TextEditingController _ctrl = TextEditingController();
  final List<Map<String, String>> _msgs = [];
  StreamSubscription? _sub;

  @override
  void initState() {
    super.initState();
    _sub = widget.aiReplies?.listen((text) {
      if (text.isNotEmpty && mounted) {
        setState(() => _msgs.add({'role': 'ai', 'text': text}));
      }
    });
  }

  @override
  void dispose() {
    _sub?.cancel();
    _ctrl.dispose();
    super.dispose();
  }

  void _send() {
    final txt = _ctrl.text.trim();
    if (txt.isEmpty) return;
    _ctrl.clear();
    setState(() => _msgs.add({'role': 'user', 'text': txt}));
    widget.onSendCommand(txt);
  }

  @override
  Widget build(BuildContext context) {
    final size = MediaQuery.of(context).size;
    final fg = widget.darkMode ? const Color(0xFFF8FAFC) : const Color(0xFF0F172A);
    final panelBg = widget.darkMode ? const Color(0xFF0D1119) : const Color(0xFFFFFFFF);
    final inputBg = widget.darkMode ? const Color(0xFF151B26) : const Color(0xFFF1F5F9);

    if (!_expanded) {
      return Positioned(
        left: _pos.dx.clamp(6.0, (size.width - 68).clamp(6.0, size.width)),
        top: _pos.dy.clamp(40.0, (size.height - 140).clamp(40.0, size.height)),
        child: GestureDetector(
          onPanUpdate: (d) {
            setState(() {
              _pos = Offset(
                (_pos.dx + d.delta.dx).clamp(6.0, size.width - 68),
                (_pos.dy + d.delta.dy).clamp(40.0, size.height - 140),
              );
            });
          },
          onTap: () => setState(() => _expanded = true),
          onDoubleTap: widget.onToggleTheme,
          child: const MhRobot3D(size: 58, state: 'idle'),
        ),
      );
    }

    return Positioned(
      right: 14,
      bottom: 86,
      width: (size.width - 28).clamp(260.0, 350.0),
      child: Material(
        color: Colors.transparent,
        child: Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: panelBg,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: const Color(0xFF38BDF8).withValues(alpha: 0.5)),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(alpha: 0.35),
                blurRadius: 16,
                offset: const Offset(0, 6),
              ),
            ],
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  GestureDetector(
                    onDoubleTap: widget.onToggleTheme,
                    child: const MhRobot3D(size: 32, state: 'idle'),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      widget.isConnected
                          ? 'Mini Assistant • Laptop Online'
                          : 'Mini Assistant • Connect PC',
                      style: TextStyle(
                        color: fg,
                        fontWeight: FontWeight.w700,
                        fontSize: 12,
                      ),
                    ),
                  ),
                  IconButton(
                    icon: Icon(Icons.minimize, color: fg, size: 18),
                    onPressed: () => setState(() => _expanded = false),
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: 170),
                child: ListView.builder(
                  shrinkWrap: true,
                  itemCount: _msgs.length,
                  itemBuilder: (_, i) {
                    final m = _msgs[i];
                    final isUser = m['role'] == 'user';
                    final text = m['text'] ?? '';
                    return Align(
                      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
                      child: GestureDetector(
                        onLongPress: () {
                          Clipboard.setData(ClipboardData(text: text));
                          ScaffoldMessenger.maybeOf(context)?.showSnackBar(
                            const SnackBar(content: Text('Copied message')),
                          );
                        },
                        child: Container(
                          margin: const EdgeInsets.symmetric(vertical: 3),
                          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                          decoration: BoxDecoration(
                            color: isUser
                                ? const Color(0xFF1D4ED8)
                                : (widget.darkMode ? const Color(0xFF182132) : const Color(0xFFE2E8F0)),
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: Text(
                            text,
                            style: TextStyle(
                              color: isUser ? Colors.white : fg,
                              fontSize: 12,
                            ),
                          ),
                        ),
                      ),
                    );
                  },
                ),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _ctrl,
                      style: TextStyle(color: fg, fontSize: 12),
                      decoration: InputDecoration(
                        hintText: 'Command laptop assistant...',
                        hintStyle: TextStyle(color: fg.withValues(alpha: 0.55), fontSize: 12),
                        filled: true,
                        fillColor: inputBg,
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(10),
                          borderSide: BorderSide.none,
                        ),
                      ),
                      onSubmitted: (_) => _send(),
                    ),
                  ),
                  const SizedBox(width: 6),
                  IconButton(
                    icon: const Icon(Icons.send_rounded, color: Color(0xFF38BDF8)),
                    onPressed: _send,
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
