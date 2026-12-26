import 'package:material_ui/material_ui.dart';

import 'look.dart';
import 'whole.dart';
import 'words.dart';

/// What one ticket shows: a picture, something large, and what it is.
typedef Shown = ({IconData icon, Color color, String big, String small});

/// A whole number of hours is one figure, the rest is written like a clock.
String hoursOf(int minutes) => minutes % 60 == 0 ? '${minutes ~/ 60}' : '${minutes ~/ 60}:${(minutes % 60).toString().padLeft(2, '0')}';

String capital(String text) => text.isEmpty ? text : text[0].toUpperCase() + text.substring(1);

List<Shown> ticketsFor(Map<String, dynamic> record) {
  final text = capital(record['text'] as String), topic = record['topic'] as String;
  final half = record['half_days'] as int?, minutes = record['overtime_minutes'] as int? ?? 0;
  if (half != null) {
    return [
      (icon: half == 2 ? Icons.wb_sunny_rounded : Icons.wb_twilight_rounded, color: amber, big: capital(t(half == 2 ? 'full' : 'half')), small: minutes > 0 ? text.split(',').first : text),
      if (minutes > 0) (icon: Icons.more_time_rounded, color: const Color(0xFFC9B8E8), big: hoursOf(minutes), small: t('overtime')),
    ];
  }
  if (record['amount_paise'] case final int paise) return [(icon: Icons.currency_rupee_rounded, color: sunset, big: rupees(paise), small: t('advance'))];
  if (record['leave_days'] case final int days) return [(icon: Icons.beach_access_rounded, color: sky, big: '$days', small: text)];
  final (icon, color) = lookOf(topic);
  return [(icon: icon, color: color, big: '', small: text)];
}

/// What a worker asks for: the large part, if there is a number, and what it is.
({String big, String small}) askedFor(Map<String, dynamic> one) {
  if (one['amount_paise'] case final int paise) return (big: rupees(paise), small: t('advance'));
  if (one['leave_days'] case final int days) return (big: '$days', small: t('leave_days'));
  return (big: '', small: capital((one['what'] ?? one['text']) as String));
}

(IconData, Color) lookOf(String topic) => switch (topic) {
  'advance' || 'wages' => (Icons.currency_rupee_rounded, sunset),
  'leave' => (Icons.beach_access_rounded, sky),
  'material' => (Icons.inventory_2_rounded, const Color(0xFFE3B587)),
  'tools' => (Icons.construction_rounded, const Color(0xFFE3B587)),
  'safety' => (Icons.warning_rounded, cream),
  'transport' => (Icons.airport_shuttle_rounded, sky),
  'times' => (Icons.schedule_rounded, const Color(0xFFC9B8E8)),
  'attendance' => (Icons.wb_sunny_rounded, amber),
  _ => (Icons.chat_bubble_rounded, cream),
};

/// A paper ticket with a coloured part to tear off.
class Ticket extends StatelessWidget {
  const Ticket(this.shown, {super.key});
  final Shown shown;

  @override
  Widget build(BuildContext context) {
    final deep = Color.lerp(shown.color, ink, .16)!;
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: ClipPath(
        clipper: const _Torn(),
        child: Container(
          color: shown.color,
          constraints: const BoxConstraints(minHeight: 84),
          child: IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Container(
                  width: _Torn.at,
                  color: deep,
                  child: Icon(shown.icon, size: 46, color: ink),
                ),
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(20, 11, 16, 9),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (shown.big.isNotEmpty)
                          FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text(shown.big, style: heavy(shown.big.contains(RegExp('[0-9]')) ? 48 : 36, ink).copyWith(height: 1.05)),
                          ),
                        Whole(child: Text(
                          shown.small,
                          style: TextStyle(color: ink, fontSize: shown.big.isEmpty ? 21 : 17, fontWeight: FontWeight.w700, height: 1.25),
                        )),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Torn extends CustomClipper<Path> {
  const _Torn();
  static const at = 84.0;

  @override
  Path getClip(Size size) {
    var paper = Path()..addRRect(RRect.fromRectAndRadius(Offset.zero & size, const Radius.circular(24)));
    final holes = Path();
    for (final (y, radius) in [(0.0, 11.0), (size.height, 11.0), for (var y = 20.0; y < size.height - 14; y += 12) (y, 2.4)]) {
      holes.addOval(Rect.fromCircle(center: Offset(at, y), radius: radius));
    }
    return paper = Path.combine(PathOperation.difference, paper, holes);
  }

  @override
  bool shouldReclip(_Torn old) => false;
}

/// Pressed onto the paper once everything is saved.
class Stamp extends StatefulWidget {
  const Stamp(this.text, {super.key});
  final String text;

  @override
  State<Stamp> createState() => _StampState();
}

class _StampState extends State<Stamp> with SingleTickerProviderStateMixin {
  late final press = AnimationController(vsync: this, duration: const Duration(milliseconds: 420));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    calm(context) ? press.value = 1 : press.forward();
  }

  @override
  void dispose() {
    press.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ScaleTransition(
    scale: Tween(begin: 2.6, end: 1.0).animate(CurvedAnimation(parent: press, curve: Curves.easeInQuart)),
    child: FadeTransition(
      opacity: press,
      child: Transform.rotate(
        angle: -.07,
        child: Container(
          padding: const EdgeInsets.fromLTRB(18, 8, 22, 6),
          decoration: BoxDecoration(
            color: paper,
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: good, width: 5),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.verified_rounded, color: good, size: 38),
              const SizedBox(width: 10),
              Flexible(child: Whole(child: Text(widget.text, style: heavy(30, good)))),
            ],
          ),
        ),
      ),
    ),
  );
}
