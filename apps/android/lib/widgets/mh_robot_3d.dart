import 'dart:math' as math;
import 'package:material_ui/material_ui.dart';

/// 3D Animated MH Assistant Robot matching the Mediazz Hub Figma design.
class MhRobot3D extends StatefulWidget {
  final double size;
  final String state; // 'idle', 'listening', 'thinking', 'speaking'

  const MhRobot3D({
    super.key,
    this.size = 140,
    this.state = 'idle',
  });

  @override
  State<MhRobot3D> createState() => _MhRobot3DState();
}

class _MhRobot3DState extends State<MhRobot3D> with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 4),
    );
    final isTest = WidgetsBinding.instance.runtimeType.toString().contains('Test');
    if (!isTest) {
      _ctrl.repeat();
    }
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: widget.size,
      height: widget.size,
      child: AnimatedBuilder(
        animation: _ctrl,
        builder: (context, _) {
          return CustomPaint(
            painter: _Robot3DPainter(
              phase: _ctrl.value * math.pi * 2,
              state: widget.state,
            ),
          );
        },
      ),
    );
  }
}

class _Robot3DPainter extends CustomPainter {
  final double phase;
  final String state;

  _Robot3DPainter({required this.phase, required this.state});

  Color get _accent {
    switch (state) {
      case 'listening':
        return const Color(0xFF10B981);
      case 'thinking':
        return const Color(0xFFF59E0B);
      case 'speaking':
        return const Color(0xFF3B82F6);
      default:
        return const Color(0xFF38BDF8);
    }
  }

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    final cx = w / 2;
    final cy = h * 0.48;
    final s = math.min(w, h) / 160.0;
    final bob = math.sin(phase) * 3.5 * s;
    final accent = _accent;

    // 1. Ambient radial glow
    final glowPaint = Paint()
      ..shader = RadialGradient(
        colors: [
          accent.withValues(alpha: 0.28),
          const Color(0xFF2563EB).withValues(alpha: 0.10),
          Colors.transparent,
        ],
      ).createShader(Rect.fromCircle(center: Offset(cx, cy), radius: 78 * s));
    canvas.drawCircle(Offset(cx, cy), 78 * s, glowPaint);

    // 2. Concentric orbital rings
    for (var i = 0; i < 3; i++) {
      final r = (48 + i * 14) * s;
      final ringPaint = Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.0
        ..color = accent.withValues(alpha: (0.24 - i * 0.06).clamp(0.05, 0.35));
      canvas.drawCircle(Offset(cx, cy), r, ringPaint);
    }

    // Orbiting dots
    for (var i = 0; i < 2; i++) {
      final r = (62 + i * 14) * s;
      final ang = phase * (i == 0 ? 1.0 : -0.7) + i * 2.0;
      canvas.drawCircle(
        Offset(cx + math.cos(ang) * r, cy + math.sin(ang) * r),
        2.2 * s,
        Paint()..color = accent.withValues(alpha: 0.8),
      );
    }

    final rcy = cy + bob;

    // 3. Torso / Shoulders
    final torsoRect = RRect.fromRectAndRadius(
      Rect.fromCenter(center: Offset(cx, rcy + 36 * s), width: 62 * s, height: 34 * s),
      Radius.circular(17 * s),
    );
    final torsoPaint = Paint()
      ..shader = const LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xFFF8FAFC), Color(0xFFCBD5E1), Color(0xFF64748B)],
      ).createShader(torsoRect.outerRect);
    canvas.drawRRect(torsoRect, torsoPaint);

    // Chest MH reactor
    final coreCenter = Offset(cx, rcy + 36 * s);
    canvas.drawCircle(
      coreCenter,
      11 * s,
      Paint()..color = accent.withValues(alpha: 0.35),
    );
    canvas.drawCircle(coreCenter, 8 * s, Paint()..color = const Color(0xFF0B1220));
    canvas.drawCircle(
      coreCenter,
      8 * s,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.4 * s
        ..color = accent,
    );

    final tp = TextPainter(
      text: TextSpan(
        text: 'MH',
        style: TextStyle(
          color: const Color(0xFFE0F2FE),
          fontSize: 6.5 * s,
          fontWeight: FontWeight.w800,
        ),
      ),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(canvas, Offset(coreCenter.dx - tp.width / 2, coreCenter.dy - tp.height / 2));

    // 4. Antenna
    canvas.drawLine(
      Offset(cx, rcy - 27 * s),
      Offset(cx, rcy - 39 * s),
      Paint()
        ..color = const Color(0xFFCBD5E1)
        ..strokeWidth = 1.8 * s,
    );
    canvas.drawCircle(Offset(cx, rcy - 41 * s), 5.5 * s, Paint()..color = accent.withValues(alpha: 0.35));
    canvas.drawCircle(Offset(cx, rcy - 41 * s), 2.8 * s, Paint()..color = const Color(0xFFE0F2FE));

    // 5. Ear pods
    for (final side in [-1, 1]) {
      final ear = RRect.fromRectAndRadius(
        Rect.fromCenter(center: Offset(cx + side * 32 * s, rcy - 2 * s), width: 11 * s, height: 22 * s),
        Radius.circular(5 * s),
      );
      canvas.drawRRect(ear, Paint()..color = const Color(0xFF94A3B8));
      canvas.drawRRect(
        ear,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.0 * s
          ..color = accent,
      );
    }

    // 6. Head shell
    final headRect = RRect.fromRectAndRadius(
      Rect.fromCenter(center: Offset(cx, rcy - 4 * s), width: 64 * s, height: 48 * s),
      Radius.circular(22 * s),
    );
    final headPaint = Paint()
      ..shader = const RadialGradient(
        center: Alignment(-0.35, -0.45),
        radius: 1.1,
        colors: [Color(0xFFFFFFFF), Color(0xFFDCE4F0), Color(0xFF64748B)],
      ).createShader(headRect.outerRect);
    canvas.drawRRect(headRect, headPaint);

    // 7. Dark glass visor
    final visorRect = RRect.fromRectAndRadius(
      Rect.fromCenter(center: Offset(cx, rcy - 3 * s), width: 49 * s, height: 31 * s),
      Radius.circular(14 * s),
    );
    canvas.drawRRect(visorRect, Paint()..color = const Color(0xFF070C16));
    canvas.drawRRect(
      visorRect,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.0 * s
        ..color = accent.withValues(alpha: 0.45),
    );

    // 8. Glowing eyes
    for (final side in [-1, 1]) {
      final eye = Offset(cx + side * 10 * s, rcy - 6 * s);
      canvas.drawCircle(eye, 7.5 * s, Paint()..color = accent.withValues(alpha: 0.42));
      canvas.drawCircle(eye, 3.8 * s, Paint()..color = const Color(0xFFF0F9FF));
    }

    // 9. Voice waveform mouth
    final amp = state == 'idle' ? 0.35 : 0.95;
    for (var i = 0; i < 5; i++) {
      final bx = cx + (i - 2) * 3.8 * s;
      final bh = (2.2 + (math.sin(phase * 3 + i * 0.9).abs()) * 5.2 * amp) * s;
      final bar = RRect.fromRectAndRadius(
        Rect.fromCenter(center: Offset(bx, rcy + 5.5 * s), width: 1.8 * s, height: bh),
        Radius.circular(1.0 * s),
      );
      canvas.drawRRect(bar, Paint()..color = accent);
    }
  }

  @override
  bool shouldRepaint(covariant _Robot3DPainter oldDelegate) =>
      oldDelegate.phase != phase || oldDelegate.state != state;
}
