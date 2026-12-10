import 'package:material_ui/material_ui.dart';
import 'package:flutter_svg/flutter_svg.dart';

/// Mediazz Hub Figma-aligned Midnight Navy & Electric Blue design system.
class MhTheme {
  static const Color blackSurface = Color(0xFF080B12);
  static const Color charcoalSurface = Color(0xFF0C111C);
  static const Color elevatedCharcoal = Color(0xFF101726);
  static const Color mutedGrey = Color(0xFF94A3B8);
  static const Color borderDark = Color(0xFF1E293B);
  static const Color electricBlue = Color(0xFF3B82F6);
  static const Color cyanAccent = Color(0xFF38BDF8);
  static const Color emeraldAccent = Color(0xFF10B981);
  static const Color silverAccent = Color(0xFFE5E7EB);

  static const Color lightCanvas = Color(0xFFF4F4F6);
  static const Color lightCard = Color(0xFFFFFFFF);
  static const Color lightBorder = Color(0xFFDCDCE0);

  static ThemeData dark() {
    return ThemeData(
      brightness: Brightness.dark,
      useMaterial3: true,
      scaffoldBackgroundColor: blackSurface,
      colorScheme: const ColorScheme.dark(
        primary: electricBlue,
        onPrimary: Colors.white,
        secondary: Color(0xFF10B981),
        onSecondary: Colors.white,
        surface: charcoalSurface,
        onSurface: Color(0xFFF8FAFC),
        outline: borderDark,
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: electricBlue,
          foregroundColor: Colors.white,
          elevation: 4,
          shadowColor: Colors.black.withValues(alpha: 0.55),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: const Color(0xFFF8FAFC),
          side: const BorderSide(color: Color(0xFF3F3F46)),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: const Color(0xFF93C5FD),
        ),
      ),
      chipTheme: ChipThemeData(
        backgroundColor: elevatedCharcoal,
        selectedColor: electricBlue.withValues(alpha: 0.28),
        labelStyle: const TextStyle(color: Color(0xFFF8FAFC), fontSize: 12),
        side: const BorderSide(color: borderDark),
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: blackSurface,
        foregroundColor: Colors.white,
        elevation: 0,
        centerTitle: false,
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: charcoalSurface,
        indicatorColor: Colors.white.withValues(alpha: 0.14),
        labelTextStyle: WidgetStateProperty.all(
          const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: elevatedCharcoal,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: borderDark),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: borderDark),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: Colors.white, width: 1.5),
        ),
      ),
    );
  }

  static ThemeData light() {
    return ThemeData(
      brightness: Brightness.light,
      useMaterial3: true,
      scaffoldBackgroundColor: lightCanvas,
      colorScheme: const ColorScheme.light(
        primary: Color(0xFF111113),
        onPrimary: Colors.white,
        secondary: Color(0xFF48484A),
        onSecondary: Colors.white,
        surface: lightCard,
        onSurface: Color(0xFF111113),
        outline: lightBorder,
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: lightCanvas,
        foregroundColor: Color(0xFF111113),
        elevation: 0,
        centerTitle: false,
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: lightCard,
        indicatorColor: Colors.black.withValues(alpha: 0.08),
        labelTextStyle: WidgetStateProperty.all(
          const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: lightCard,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: lightBorder),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: lightBorder),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(12),
          borderSide: const BorderSide(color: Color(0xFF111113), width: 1.5),
        ),
      ),
    );
  }
}

/// Lightweight 3D-style layered monochrome card without heavy GPU effects.
class MhSurfaceCard extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final VoidCallback? onTap;

  const MhSurfaceCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final bg = isDark ? MhTheme.charcoalSurface : MhTheme.lightCard;
    final topHighlight =
        isDark ? Colors.white.withValues(alpha: 0.08) : Colors.black.withValues(alpha: 0.06);
    final shadowColor =
        isDark ? Colors.black.withValues(alpha: 0.55) : Colors.black.withValues(alpha: 0.09);

    final content = Container(
      decoration: BoxDecoration(
        gradient: isDark
            ? const LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [Color(0xFF1A1A1F), Color(0xFF111114)],
              )
            : null,
        color: isDark ? null : bg,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: topHighlight, width: 1),
        boxShadow: [
          BoxShadow(
            color: shadowColor,
            blurRadius: 18,
            offset: const Offset(0, 8),
          ),
          if (isDark)
            BoxShadow(
              color: Colors.white.withValues(alpha: 0.03),
              blurRadius: 1,
              offset: const Offset(0, -1),
            ),
        ],
      ),
      child: Material(
        type: MaterialType.transparency,
        borderRadius: BorderRadius.circular(18),
        child: Padding(
          padding: padding,
          child: child,
        ),
      ),
    );

    if (onTap == null) return content;
    return Material(
      color: Colors.transparent,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: content,
      ),
    );
  }
}

/// Mediazz Hub brand logo widget using the SVG asset.
class MhLogoBadge extends StatelessWidget {
  final double size;

  const MhLogoBadge({super.key, this.size = 42});

  @override
  Widget build(BuildContext context) {
    return ClipOval(
      child: Image.asset(
        'assets/brand/mh_logo.png',
        width: size,
        height: size,
        fit: BoxFit.cover,
      ),
    );
  }
}
