import 'package:material_ui/material_ui.dart';
import '../theme/mh_theme.dart';
import '../widgets/mh_robot_3d.dart';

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
      duration: const Duration(milliseconds: 1850),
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
      body: Container(
        decoration: const BoxDecoration(
          gradient: RadialGradient(
            center: Alignment(0, -0.25),
            radius: 0.95,
            colors: [
              Color(0xFF102042),
              MhTheme.blackSurface,
            ],
          ),
        ),
        child: Center(
          child: AnimatedBuilder(
            animation: _ctrl,
            builder: (context, _) {
              final t = Curves.easeOutCubic.transform(_ctrl.value);
              final scale = 0.82 + 0.18 * t;
              return Opacity(
                opacity: (t * 1.45).clamp(0.0, 1.0),
                child: Transform.scale(
                  scale: scale,
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const MhRobot3D(size: 168, state: 'speaking'),
                      const SizedBox(height: 18),
                      const Text(
                        'MH ASSISTANT',
                        style: TextStyle(
                          fontSize: 28,
                          fontWeight: FontWeight.w800,
                          letterSpacing: 1.4,
                          color: Colors.white,
                        ),
                      ),
                      const SizedBox(height: 4),
                      const Text(
                        'by Mediazz Hub',
                        style: TextStyle(
                          fontSize: 12,
                          color: MhTheme.mutedGrey,
                          letterSpacing: 0.8,
                        ),
                      ),
                      const SizedBox(height: 10),
                      const Text(
                        'Your computer. Intelligently operated.',
                        style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          color: MhTheme.cyanAccent,
                        ),
                      ),
                      const SizedBox(height: 24),
                      SizedBox(
                        width: 170,
                        child: ClipRRect(
                          borderRadius: BorderRadius.circular(4),
                          child: LinearProgressIndicator(
                            value: _ctrl.value,
                            minHeight: 4,
                            backgroundColor: MhTheme.elevatedCharcoal,
                            valueColor: const AlwaysStoppedAnimation<Color>(MhTheme.electricBlue),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}
