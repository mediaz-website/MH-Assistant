import 'dart:math' as math;
import 'package:material_ui/material_ui.dart';
import '../theme/mh_theme.dart';

class MhSplashScreen extends StatefulWidget {
  final VoidCallback onFinished;

  const MhSplashScreen({super.key, required this.onFinished});

  @override
  State<MhSplashScreen> createState() => _MhSplashScreenState();
}

class _MhSplashScreenState extends State<MhSplashScreen>
    with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1600),
    )..forward();
    _ctrl.addStatusListener((status) {
      if (status == AnimationStatus.completed && mounted) {
        widget.onFinished();
      }
    });
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: MhTheme.blackSurface,
      body: Center(
        child: AnimatedBuilder(
          animation: _ctrl,
          builder: (context, _) {
            final t = Curves.easeOutCubic.transform(_ctrl.value);
            final rotY = (1 - t) * math.pi * 0.45;
            final scale = 0.85 + 0.15 * t;
            return Opacity(
              opacity: (t * 1.4).clamp(0.0, 1.0),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Transform(
                    alignment: Alignment.center,
                    transform: Matrix4.identity()
                      ..setEntry(3, 2, 0.0018)
                      ..rotateY(rotY)
                      ..scaleByDouble(scale, scale, scale, 1.0),
                    child: Container(
                      padding: const EdgeInsets.all(6),
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        boxShadow: [
                          BoxShadow(
                            color: MhTheme.electricBlue.withValues(alpha: 0.35),
                            blurRadius: 34,
                            spreadRadius: 4,
                          ),
                        ],
                      ),
                      child: const MhLogoBadge(size: 108),
                    ),
                  ),
                  const SizedBox(height: 24),
                  ShaderMask(
                    shaderCallback: (bounds) {
                      final sweep = (_ctrl.value * 2.0) - 0.5;
                      return LinearGradient(
                        begin: Alignment(sweep - 0.4, 0),
                        end: Alignment(sweep + 0.4, 0),
                        colors: const [
                          Color(0xFFA1A1AA),
                          Colors.white,
                          Color(0xFFA1A1AA),
                        ],
                      ).createShader(bounds);
                    },
                    child: const Text(
                      'MH Assistant',
                      style: TextStyle(
                        fontSize: 30,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 0.6,
                        color: Colors.white,
                      ),
                    ),
                  ),
                  const SizedBox(height: 6),
                  const Text(
                    'Intelligent Remote Control',
                    style: TextStyle(
                      fontSize: 13,
                      color: MhTheme.mutedGrey,
                      letterSpacing: 0.8,
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}
