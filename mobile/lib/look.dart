import 'package:material_ui/material_ui.dart';

import 'whole.dart';
/// The colours of the demo video: a site at night, the lamps on it, and the sky behind it. Red is only for danger, green only for a yes.
const night = Color(0xFF0E1626), navy = Color(0xFF1D2A45), ink = Color(0xFF131C29);
const amber = Color(0xFFF5A300), sunset = Color(0xFFEE8238), dusk = Color(0xFF4B3D63), brick = Color(0xFFA54A35);
const cream = Color(0xFFF7EAD0), paper = Color(0xFFFFF8E9), sky = Color(0xFF9CCBE8);
const alarm = Color(0xFFC62828), good = Color(0xFF1C7A45);
const onNight = Color(0xFFD5DCE8), onPaper = Color(0xFF5B5442);

const _scripts = [
  'AnekDevanagari',
  'AnekBangla',
  'AnekGujarati',
  'AnekGurmukhi',
  'AnekOdia',
  'AnekTamil',
  'AnekTelugu',
  'AnekKannada',
  'AnekMalayalam',
];

/// The person asked the phone for less movement.
bool calm(BuildContext context) => MediaQuery.of(context).disableAnimations;

TextStyle heavy(double size, [Color? color]) => TextStyle(fontSize: size, fontWeight: FontWeight.w800, height: 1.15, color: color);

ThemeData look() {
  final scheme = ColorScheme.fromSeed(seedColor: amber, brightness: Brightness.dark).copyWith(
    primary: amber,
    onPrimary: ink,
    surface: night,
    onSurface: Colors.white,
    onSurfaceVariant: onNight,
    error: alarm,
    onError: Colors.white,
  );
  const tall = Size(64, 64);
  final shape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(26));
  const padding = EdgeInsets.symmetric(horizontal: 20, vertical: 12);
  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: night,
    fontFamily: 'AnekLatin',
    fontFamilyFallback: _scripts,
    textTheme: const TextTheme(bodyMedium: TextStyle(fontSize: 18, height: 1.35)),
    pageTransitionsTheme: const PageTransitionsTheme(builders: {TargetPlatform.android: _RiseIn()}),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(minimumSize: tall, shape: shape, padding: padding, textStyle: _button),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(minimumSize: const Size(56, 56), foregroundColor: Colors.white, textStyle: _button),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: paper,
      showDragHandle: true,
      dragHandleColor: Color(0xFFB9AD92),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(36))),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: paper,
      hintStyle: const TextStyle(color: onPaper, fontSize: 18),
      labelStyle: const TextStyle(color: onPaper, fontSize: 18),
      floatingLabelStyle: const TextStyle(color: cream, fontSize: 18, fontWeight: FontWeight.w700),
      contentPadding: const EdgeInsets.symmetric(horizontal: 22, vertical: 18),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(28), borderSide: BorderSide.none),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(28),
        borderSide: const BorderSide(color: amber, width: 3),
      ),
    ),
  );
}

const _button = TextStyle(fontSize: 21, fontWeight: FontWeight.w800, height: 1.15, fontFamily: 'AnekLatin', fontFamilyFallback: _scripts);

/// A new page comes up from the ground of the old one.
class _RiseIn extends PageTransitionsBuilder {
  const _RiseIn();

  @override
  Widget buildTransitions<T>(PageRoute<T> route, BuildContext context, Animation<double> now, Animation<double> under, Widget child) {
    if (calm(context)) return child;
    final eased = CurvedAnimation(parent: now, curve: Curves.easeOutCubic, reverseCurve: Curves.easeInCubic);
    return FadeTransition(
      opacity: eased,
      child: SlideTransition(
        position: Tween(begin: const Offset(0, .08), end: Offset.zero).animate(eased),
        child: child,
      ),
    );
  }
}

/// Keeps the clock of the phone readable over whatever is scrolled below it.
class UnderTheClock extends StatelessWidget {
  const UnderTheClock({super.key});

  @override
  Widget build(BuildContext context) => Positioned(
    left: 0,
    right: 0,
    top: 0,
    height: MediaQuery.paddingOf(context).top + 12,
    child: const IgnorePointer(
      child: DecoratedBox(
        decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [night, Color(0xD90E1626), Color(0x000E1626)], stops: [0, .7, 1])),
      ),
    ),
  );
}

/// One area of colour with big round corners.
class Area extends StatelessWidget {
  const Area({super.key, required this.color, required this.child, this.onTap, this.padding = const EdgeInsets.all(22)});
  final Color color;
  final Widget child;
  final VoidCallback? onTap;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) => Material(
    color: color,
    borderRadius: BorderRadius.circular(34),
    clipBehavior: Clip.antiAlias,
    child: DefaultTextStyle.merge(
      style: TextStyle(color: inkOn(color)),
      child: IconTheme.merge(
        data: IconThemeData(color: inkOn(color)),
        child: InkWell(
          onTap: onTap,
          child: Padding(padding: padding, child: child),
        ),
      ),
    ),
  );
}

Color inkOn(Color back) => back.computeLuminance() > .22 ? ink : Colors.white;

/// What went wrong, or what has to be done first. It is not a danger, so it is not red.
class Message extends StatelessWidget {
  const Message(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    child: Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Area(
        color: cream,
        padding: const EdgeInsets.all(18),
        child: Row(
          children: [
            const Icon(Icons.info_rounded, size: 34, color: brick),
            const SizedBox(width: 14),
            Expanded(
              child: Whole(child: Text(text, style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w700, height: 1.3))),
            ),
          ],
        ),
      ),
    ),
  );
}

/// Comes in with a small drop, the next one a moment later.
class DropIn extends StatefulWidget {
  const DropIn({super.key, required this.child, this.turn = 0, this.tilt = .03});
  final Widget child;
  final int turn;
  final double tilt;

  @override
  State<DropIn> createState() => _DropInState();
}

class _DropInState extends State<DropIn> with SingleTickerProviderStateMixin {
  late final move = AnimationController(vsync: this, duration: Duration(milliseconds: 520 + widget.turn * 170));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (calm(context)) {
      move.value = 1;
    } else if (!move.isAnimating && move.value == 0) {
      move.forward();
    }
  }

  @override
  void dispose() {
    move.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final wait = widget.turn * 170 / (520 + widget.turn * 170);
    final now = CurvedAnimation(
      parent: move,
      curve: Interval(wait, 1, curve: Curves.easeOutBack),
    );
    return AnimatedBuilder(
      animation: now,
      child: widget.child,
      builder: (_, child) => Opacity(
        opacity: (now.value * 1.6).clamp(0, 1),
        child: Transform.translate(
          offset: Offset(0, (now.value - 1) * 90),
          child: Transform.rotate(angle: (1 - now.value) * widget.tilt, child: child),
        ),
      ),
    );
  }
}

/// The floating bar with room for the raised button in its middle.
class Dock extends StatelessWidget {
  const Dock({super.key, required this.left, required this.right, required this.middle, required this.size});
  final Widget left, right, middle;

  /// How wide the raised button is.
  final double size;

  static const height = 78.0, gap = 14.0;

  /// The room a page has to leave free at its end.
  static double room(BuildContext context) => height + gap * 2 + MediaQuery.paddingOf(context).bottom + 34;

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.fromLTRB(gap, 0, gap, gap + MediaQuery.paddingOf(context).bottom),
    child: Stack(
      clipBehavior: Clip.none,
      alignment: Alignment.bottomCenter,
      children: [
        // What is scrolled below the bar fades into the night, and nothing of it is seen behind the button.
        Positioned(
          left: -gap,
          right: -gap,
          top: -44,
          height: 41,
          child: const IgnorePointer(
            child: DecoratedBox(
              decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0x000E1626), night])),
            ),
          ),
        ),
        Positioned(
          left: -gap,
          right: -gap,
          top: -4,
          bottom: -gap - MediaQuery.paddingOf(context).bottom,
          child: const IgnorePointer(child: ColoredBox(color: night)),
        ),
        Container(
          height: height,
          decoration: BoxDecoration(
            color: const Color(0xFF2A3957),
            borderRadius: BorderRadius.circular(height / 2),
            boxShadow: const [BoxShadow(color: Color(0x73000000), blurRadius: 26, offset: Offset(0, 10))],
          ),
          child: Row(
            children: [
              Expanded(child: left),
              SizedBox(width: size + 6),
              Expanded(child: right),
            ],
          ),
        ),
        Padding(padding: const EdgeInsets.only(bottom: 10), child: middle),
      ],
    ),
  );
}

class DockItem extends StatelessWidget {
  const DockItem({super.key, required this.icon, required this.label, required this.chosen, required this.onTap, this.count = 0});
  final IconData icon;
  final String label;
  final bool chosen;
  final VoidCallback onTap;
  final int count;

  @override
  Widget build(BuildContext context) {
    final color = chosen ? const Color(0xFFFFC64D) : onNight;
    return Semantics(
      button: true,
      selected: chosen,
      child: InkWell(
        borderRadius: BorderRadius.circular(Dock.height / 2),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Badge(
                isLabelVisible: count > 0,
                backgroundColor: sunset,
                textColor: ink,
                largeSize: 22,
                label: Whole(child: Text('$count', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800, height: 1.3))),
                child: Icon(icon, color: color, size: 30),
              ),
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    label,
                    style: TextStyle(color: color, fontSize: 16, fontWeight: FontWeight.w700),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
