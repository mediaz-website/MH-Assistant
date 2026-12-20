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
                      const MhRobot3D(size: 112, state: 'idle'),
                      const SizedBox(height: 4),
                      const Text(
                        'Ready to assist',
                        style: TextStyle(
                          fontSize: 8.5,
                          fontWeight: FontWeight.w500,
                          color: MhTheme.mutedGrey,
                          letterSpacing: 0.3,
                        ),
                      ),
                      const SizedBox(height: 4),
                      const Text(
                        'MH ASSISTANT',
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w600,
                          letterSpacing: 1.6,
                          color: Colors.white70,
                        ),
                      ),
                      const SizedBox(height: 3),
                      const Text(
                        'Loading...',
                        style: TextStyle(
                          fontSize: 8.5,
                          fontWeight: FontWeight.w500,
                          color: MhTheme.mutedGrey,
                        ),
                      ),
                      const SizedBox(height: 14),
                      SizedBox(
                        width: 110,
                        child: ClipRRect(
                          borderRadius: BorderRadius.circular(3),
                          child: LinearProgressIndicator(
                            value: _ctrl.value,
                            minHeight: 3,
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
