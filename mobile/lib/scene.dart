import 'dart:math';
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';

import 'whole.dart';
import 'look.dart';

/// Reads the drawings of the demo video, which are written as SVG paths.
Path svg(String drawing) {
  final path = Path(), parts = RegExp(r'[a-zA-Z]|-?(?:\d*\.\d+|\d+)').allMatches(drawing).map((one) => one[0]!).toList();
  var x = 0.0, y = 0.0, startX = 0.0, startY = 0.0, bendX = 0.0, bendY = 0.0, at = 0;
  var letter = 'M';
  double next() => double.parse(parts[at++]);
  while (at < parts.length) {
    if (RegExp('[a-zA-Z]').hasMatch(parts[at])) letter = parts[at++];
    final near = letter == letter.toLowerCase(), fromX = near ? x : 0.0, fromY = near ? y : 0.0;
    switch (letter.toLowerCase()) {
      case 'z':
        path.close();
        x = startX;
        y = startY;
      case 'h':
        path.lineTo(x = fromX + next(), y);
      case 'v':
        path.lineTo(x, y = fromY + next());
      case 'm':
        path.moveTo(x = startX = fromX + next(), y = startY = fromY + next());
        letter = near ? 'l' : 'L';
      case 'l':
        path.lineTo(x = fromX + next(), y = fromY + next());
      case 'q':
        final a = fromX + next(), b = fromY + next();
        path.quadraticBezierTo(a, b, x = fromX + next(), y = fromY + next());
      case 'c' || 's':
        final smooth = letter.toLowerCase() == 's';
        final a = smooth ? 2 * x - bendX : fromX + next(), b = smooth ? 2 * y - bendY : fromY + next();
        bendX = fromX + next();
        bendY = fromY + next();
        path.cubicTo(a, b, bendX, bendY, x = fromX + next(), y = fromY + next());
        continue;
    }
    bendX = x;
    bendY = y;
  }
  return path;
}

enum DayPart {
  morning('hello_morning', [Color(0xFF27406B), Color(0xFF6E6C94), Color(0xFFE79A72), Color(0xFFFFD79A)], Color(0xFFB9836F)),
  noon('hello_afternoon', [Color(0xFF1B5488), Color(0xFF2F78AE), Color(0xFF7DB9DA), Color(0xFFD9EDEA)], Color(0xFF7FA6B8)),
  evening('hello_evening', [Color(0xFF16213A), Color(0xFF4B3D63), Color(0xFFC0614A), Color(0xFFF3A64A)], Color(0xFF8F4B4C)),
  night('hello', [Color(0xFF070D19), Color(0xFF101B33), Color(0xFF223354), Color(0xFF3C4B70)], Color(0xFF1C2946));

  const DayPart(this.greeting, this.sky, this.town);
  final String greeting;
  final List<Color> sky;
  final Color town;

  static DayPart at(DateTime now) => switch (now.hour) {
    >= 5 && < 11 => morning,
    >= 11 && < 16 => noon,
    >= 16 && < 20 => evening,
    _ => night,
  };
}

/// The construction site of the demo video, drawn live: the sky, clouds that drift, a crane that turns, the frame of the house
/// and, close by, the worker with the phone.
class SiteScene extends StatefulWidget {
  const SiteScene({super.key, required this.part, this.horizon = .7, this.worker = 0, this.workerAt = .74, this.houseAt = -.34, this.rise = 1});
  final DayPart part;

  /// Where the ground begins, from the top.
  final double horizon;

  /// How tall the worker is, as a part of the height of the sky. Nobody at 0.
  final double worker;
  final double workerAt, houseAt;

  /// How tall the crane and the house are. Less than 1 leaves the upper sky free for words.
  final double rise;

  @override
  State<SiteScene> createState() => _SiteSceneState();
}

class _SiteSceneState extends State<SiteScene> with SingleTickerProviderStateMixin {
  late final clock = AnimationController(vsync: this, duration: const Duration(seconds: 90), value: .13);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    calm(context) ? clock.stop() : clock.repeat();
  }

  @override
  void dispose() {
    clock.dispose();
    super.dispose();
  }

  Widget layer(void Function(Canvas canvas, Size size, double time) draw, {bool moves = false}) => Positioned.fill(
    child: RepaintBoundary(
      child: CustomPaint(painter: _Layer(draw, moves ? clock : null, (widget.part, widget.horizon, widget.worker, widget.workerAt, widget.houseAt, widget.rise))),
    ),
  );

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: ClipRect(
      child: Stack(
        children: [
          layer((canvas, size, _) => _sky(canvas, size, widget.part, widget.horizon)),
          layer((canvas, size, time) => _clouds(canvas, size, time, widget.part, widget.horizon), moves: true),
          layer((canvas, size, _) => _town(canvas, size, widget.part, widget.horizon)),
          layer((canvas, size, time) => _crane(canvas, size, time, widget.part, widget.horizon, widget.rise), moves: true),
          layer((canvas, size, _) => _house(canvas, size, widget.part, widget.horizon, widget.houseAt, widget.rise)),
          if (widget.worker > 0) layer((canvas, size, time) => _worker(canvas, size, time, widget), moves: true),
        ],
      ),
    ),
  );
}

class _Layer extends CustomPainter {
  _Layer(this.draw, this.clock, this.of) : super(repaint: clock);
  final void Function(Canvas canvas, Size size, double time) draw;
  final Animation<double>? clock;
  final Object of;

  @override
  void paint(Canvas canvas, Size size) => draw(canvas, size, clock?.value ?? 0);

  @override
  bool shouldRepaint(_Layer old) => old.of != of;
}

Paint fill(Color color) => Paint()..color = color;

Paint line(Color color, double width) => Paint()
  ..color = color
  ..strokeWidth = width
  ..style = PaintingStyle.stroke
  ..strokeCap = StrokeCap.round
  ..strokeJoin = StrokeJoin.round;

void _sky(Canvas canvas, Size size, DayPart part, double horizon) {
  final ground = size.height * horizon, whole = Offset.zero & size;
  canvas.drawRect(whole, Paint()..shader = ui.Gradient.linear(Offset.zero, Offset(0, ground), part.sky, const [0, .4, .78, 1]));
  if (part == DayPart.night) {
    final chance = Random(4);
    for (var i = 0; i < 70; i++) {
      final far = chance.nextDouble();
      canvas.drawCircle(
        Offset(chance.nextDouble() * size.width, chance.nextDouble() * ground * .7),
        .7 + far * 1.1,
        fill(cream.withValues(alpha: .35 + far * .5)),
      );
    }
    final moon = Offset(size.width * .78, ground * .3);
    canvas.drawCircle(moon, 60, Paint()..shader = ui.Gradient.radial(moon, 60, [const Color(0x55F7EAD0), const Color(0x00F7EAD0)]));
    canvas.drawPath(
      Path.combine(
        PathOperation.difference,
        Path()..addOval(Rect.fromCircle(center: moon, radius: 26)),
        Path()..addOval(Rect.fromCircle(center: moon + const Offset(-13, -7), radius: 23)),
      ),
      fill(cream),
    );
    return;
  }
  final (place, radius) = switch (part) {
    DayPart.morning => (Offset(size.width * .24, ground * .8), 40.0),
    DayPart.noon => (Offset(size.width * .82, ground * .34), 34.0),
    _ => (Offset(size.width * .55, ground * .87), 50.0),
  };
  canvas.drawCircle(
    place,
    radius * 4.4,
    Paint()..shader = ui.Gradient.radial(place, radius * 4.4, [const Color(0x99FFD894), const Color(0x00FFD894)], const [.1, 1]),
  );
  canvas.drawCircle(place, radius, fill(part == DayPart.noon ? const Color(0xFFFFF3CF) : const Color(0xFFFFD894)));
}

final _cloud = svg('M0 44c0-14 12-20 26-18c4-18 24-26 42-20c12-12 40-10 48 8c18-6 38 2 40 18c14 0 24 4 24 12z');

void _clouds(Canvas canvas, Size size, double time, DayPart part, double horizon) {
  final ground = size.height * horizon;
  const shapes = [(.05, .30, 1.0, 1, .30), (.55, .44, 1.35, 1, .20), (.30, .58, .8, 2, .26), (.85, .66, 1.1, 2, .16)];
  for (final (start, height, big, rounds, light) in shapes) {
    final wide = 180 * big, x = ((start + time * rounds) % 1) * (size.width + wide) - wide;
    canvas.save();
    canvas.translate(x, ground * height);
    canvas.scale(big);
    canvas.drawPath(_cloud, fill((part == DayPart.night ? const Color(0xFF8FA3CC) : cream).withValues(alpha: part == DayPart.noon ? light * 2.4 : light)));
    canvas.restore();
  }
}

final _roofs = svg('M0 0v-90h80v-50h70v80h90v-120h64v90h110v-60h80v100h90v-130h70v80h110v-60h116v-40h90v110h120v-70h90v160z');

void _town(Canvas canvas, Size size, DayPart part, double horizon) {
  canvas.save();
  canvas.translate(-30, size.height * horizon + 2);
  final scale = size.width / 900;
  canvas.scale(scale);
  canvas.drawPath(_roofs, fill(part.town));
  canvas.restore();
}

void _crane(Canvas canvas, Size size, double time, DayPart part, double horizon, double rise) {
  final ground = size.height * horizon, scale = ground * rise * .8 / 742;
  final steel = Color.lerp(const Color(0xFF2C2A45), part.sky[1], part == DayPart.night ? .55 : .12)!;
  final pen = line(steel, 8);
  canvas.save();
  canvas.translate(size.width * .73, ground);
  canvas.scale(scale);
  canvas.drawPath(svg('M-11 0V-692M11 0V-692'), pen);
  for (var step = 0; step < 17; step++) {
    canvas.drawLine(Offset(-11, -672.0 + step * 40), Offset(11, -634.0 + step * 40), line(steel, 4));
  }
  canvas.drawRect(const Rect.fromLTWH(-20, -700, 46, 40), fill(steel));
  canvas.drawRect(const Rect.fromLTWH(-15, -694, 20, 18), fill(amber.withValues(alpha: .8)));
  // Seen from the side, a crane that turns only looks shorter and longer.
  final turn = cos(sin(time * 2 * pi * 2) * .85), swing = sin(time * 2 * pi * 20) * 5;
  canvas.scale(turn, 1);
  canvas.drawPath(svg('M-430 -684H250M-430 -664H250M0 -742L-330 -684M0 -742L200 -684M0 -692v-50'), pen);
  for (var step = 0; step < 17; step++) {
    canvas.drawLine(Offset(-430.0 + step * 40, -664), Offset(-410.0 + step * 40, -684), line(steel, 4));
  }
  canvas.drawRect(const Rect.fromLTWH(190, -690, 60, 52), fill(steel));
  final hook = -330 + sin(time * 2 * pi * 3) * 60;
  canvas.drawLine(Offset(hook, -664), Offset(hook + swing, -520), line(steel, 5));
  canvas.drawRect(Rect.fromLTWH(hook + swing - 34, -520, 68, 34), fill(sunset));
  canvas.drawRect(Rect.fromLTWH(hook + swing - 34, -506, 68, 6), fill(cream));
  canvas.restore();
}

void _house(Canvas canvas, Size size, DayPart part, double horizon, double at, double rise) {
  final ground = size.height * horizon, scale = ground * rise * .56 / 732;
  const frame = Color(0xFF121B2B), wall = Color(0xFF1D2A40);
  double column(int i) => i * 168.0;
  double floor(int f) => -f * 122.0;
  final light = part == DayPart.noon ? .28 : .85;
  canvas.save();
  canvas.translate(size.width * at, ground);
  canvas.scale(scale);
  for (var f = 0; f < 3; f++) {
    for (var i = 0; i < 5; i++) {
      if ((f * 2 + i) % 3 == 0) continue;
      canvas.drawRect(Rect.fromLTWH(column(i) + 9, floor(f + 1) + 17, 150, 105), fill(wall));
    }
  }
  for (final (i, f) in const [(2, 1), (4, 2), (3, 4), (4, 0)]) {
    final room = Rect.fromLTWH(column(i) + 9, floor(f + 1) + 17, 150, 105), lamp = room.topCenter + const Offset(0, 34);
    canvas.drawRect(room, fill(const Color(0xFFF8C75C).withValues(alpha: light * .55)));
    canvas.drawCircle(lamp, 60, Paint()..shader = ui.Gradient.radial(lamp, 60, [const Color(0xFFFFF0C2).withValues(alpha: light), const Color(0x00FFE9A8)]));
    canvas.drawLine(room.topCenter, lamp, line(cream, 4));
    canvas.drawCircle(lamp, 9, fill(const Color(0xFFFFF6DC)));
  }
  // Two people at work up there.
  for (final (x, y, vest) in const [(560.0, -488.0, sunset), (230.0, -732.0, amber)]) {
    canvas.drawRect(Rect.fromLTWH(x, y - 40, 7, 40), fill(frame));
    canvas.drawRect(Rect.fromLTWH(x + 13, y - 40, 7, 40), fill(frame));
    canvas.drawRRect(RRect.fromRectAndRadius(Rect.fromLTWH(x - 3, y - 78, 26, 42), const Radius.circular(6)), fill(vest));
    canvas.drawCircle(Offset(x + 10, y - 88), 10, fill(const Color(0xFF96603C)));
    canvas.drawArc(Rect.fromCircle(center: Offset(x + 10, y - 91), radius: 13), pi, pi, true, fill(const Color(0xFFFFC64D)));
  }
  for (var f = 1; f <= 6; f++) {
    canvas.drawRect(Rect.fromLTWH(-26, floor(f), 892, 17), fill(frame));
  }
  for (var f = 0; f < 6; f++) {
    for (var i = 0; i <= 5; i++) {
      canvas.drawRect(Rect.fromLTWH(column(i) - 9, floor(f + 1), 18, 122), fill(frame));
    }
  }
  for (var i = 0; i <= 5; i++) {
    for (final rod in const [-6, 0, 6]) {
      canvas.drawLine(Offset(column(i) + rod, floor(6)), Offset(column(i) + rod, floor(6) - 34), line(frame, 3));
    }
  }
  canvas.drawPath(svg('M884 0V-742M932 0V-742'), line(frame, 6));
  for (var f = 0; f < 12; f++) {
    canvas.drawPath(svg('M880 ${-10 - f * 62}h56l-54-58'), line(frame, 3.5));
  }
  canvas.restore();
  final earth = Rect.fromLTRB(0, ground, size.width, size.height);
  canvas.drawRect(earth, fill(night));
  canvas.drawRect(Rect.fromLTWH(0, ground, size.width, 3), fill(part.sky[3].withValues(alpha: .45)));
}

final _still = [
  (svg('M58 300L52 540h42l10-190 16 190h42L160 300z'), const Color(0xFF24344F)),
  (svg('M46 532h50v22H30c0-14 8-20 16-22zM116 532h50c0 0 2 10 2 22h-66c0-14 6-20 14-22z'), const Color(0xFF5B3D26)),
  (svg('M162 150c26 14 34 60 36 104 1 24-4 52-8 74l-22-4c2-30 0-60-10-88z'), const Color(0xFF3A6EA5)),
  (Path()..addOval(Rect.fromCircle(center: const Offset(179, 334), radius: 13)), const Color(0xFFA56A43)),
  (svg('M88 92h42v44H88z'), const Color(0xFF96603C)),
  (svg('M54 146c10-16 34-20 54-20s46 4 56 20l4 164H48z'), const Color(0xFF3A6EA5)),
  (svg('M60 140l24-13 8 46h32l8-46 24 13 8 172H50z'), const Color(0xFFE8772E)),
  (svg('M52 232h112v17H51zM51 270h114v17H50zM76 131l12-5 6 47 0 59H80zM140 131l-12-5-6 47v59h14z'), cream),
];
final _head = [
  (svg('M70 62c0-34 18-48 40-48s40 16 40 50-18 52-40 52-40-20-40-54z'), const Color(0xFFA56A43)),
  (svg('M80 84c-2 14 12 34 30 34 16 0 30-10 36-28-10 10-22 12-34 10-14 0-24-6-32-16z'), const Color(0x802A1D16)),
];
final _brows = svg('M80 59q6-3 11 0M103 59q6-3 11 0'), _nose = svg('M97 66l-7 17h9'), _smile = svg('M90 97q9 6 19 1');
final _helmet = [
  (svg('M58 48c0-40 24-60 54-60s52 22 52 58z'), amber),
  (svg('M42 44h124c4 0 4 12 0 12H46c-8 0-10-12-4-12z'), const Color(0xFFD98C00)),
  (svg('M102-12h16l4 56h-20z'), const Color(0xFFFFC64D)),
];
final _shoulder = svg('M56 152c-24 18-34 60-32 96 4 14 18 14 26 6l-2-20 20-40z');
final _sleeve = svg('M24 240c-2 14 10 24 22 18l10-108-20-6z');

void _worker(Canvas canvas, Size size, double time, SiteScene scene) {
  const eye = Color(0xFF24180F), dark = Color(0xFF24180F);
  final ground = size.height * scene.horizon, scale = ground * scene.worker / 566;
  canvas.save();
  canvas.translate(size.width * scene.workerAt - 100 * scale, ground + 14 - 554 * scale);
  canvas.scale(scale);
  canvas.drawOval(Rect.fromCenter(center: const Offset(100, 556), width: 300, height: 26), fill(const Color(0x66000000)));
  for (final (shape, color) in _still) {
    canvas.drawPath(shape, fill(color));
  }
  // The head nods a little while listening to the phone.
  canvas.save();
  canvas.translate(110, 116);
  canvas.rotate(sin(time * 2 * pi * 22) * .025);
  canvas.translate(-110, -116);
  for (final (shape, color) in _head) {
    canvas.drawPath(shape, fill(color));
  }
  final blink = (time * 90) % 4.2 < .13;
  for (final x in const [86.0, 109.0]) {
    canvas.drawOval(Rect.fromCenter(center: Offset(x, 68), width: 7, height: blink ? 1.5 : 10), fill(eye));
  }
  canvas.drawPath(_brows, line(dark, 3));
  canvas.drawPath(_nose, line(const Color(0xFF7D4C2C), 3.5));
  canvas.drawPath(_smile, line(const Color(0xFF4D2A18), 4));
  for (final (shape, color) in _helmet) {
    canvas.drawPath(shape, fill(color));
  }
  canvas.restore();
  canvas.drawPath(_shoulder, fill(const Color(0xFF3A6EA5)));
  canvas.save();
  canvas.translate(38, 246);
  canvas.rotate(sin(time * 2 * pi * 15) * .03);
  canvas.translate(-38, -246);
  canvas.drawPath(_sleeve, fill(const Color(0xFF3A6EA5)));
  canvas.drawCircle(const Offset(46, 136), 15, fill(const Color(0xFFA56A43)));
  canvas.translate(38, 110);
  canvas.rotate(-8 * pi / 180);
  canvas.drawRRect(RRect.fromLTRBR(-14, -28, 14, 28, const Radius.circular(6)), fill(const Color(0xFF0C1320)));
  canvas.drawRRect(RRect.fromLTRBR(-10, -23, 10, 21, const Radius.circular(3)), fill(const Color(0xFFFFE2A3)));
  canvas.restore();
  canvas.restore();
}

/// The upper part of a page: the site at this time of the day, and the title in its sky.
class SceneHead extends StatelessWidget {
  const SceneHead({super.key, required this.title, this.under = '', this.corner, this.height = 296, this.houseAt = .34, this.rise = .64, this.child});
  final String title, under;
  final Widget? corner, child;
  final double height, houseAt, rise;

  @override
  Widget build(BuildContext context) {
    final top = MediaQuery.paddingOf(context).top;
    return Stack(
      children: [
        Positioned.fill(child: SiteScene(part: DayPart.at(DateTime.now()), horizon: .97, houseAt: houseAt, rise: rise)),
        const Positioned.fill(
          child: DecoratedBox(
            decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0xD90E1626), Color(0xB30E1626), Color(0x000E1626)], stops: [0, .5, .92])),
          ),
        ),
        ConstrainedBox(
          constraints: BoxConstraints(minHeight: height + top, minWidth: double.infinity),
          child: Padding(
            padding: EdgeInsets.fromLTRB(22, top + 12, 14, 44),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Semantics(header: true, child: Whole(child: Text(title, style: heavy(40, Colors.white)))),
                          if (under.isNotEmpty) ...[const SizedBox(height: 2), Whole(child: Text(under, style: heavy(20, const Color(0xFFFFE0A3))))],
                        ],
                      ),
                    ),
                    ?corner,
                  ],
                ),
                ?child,
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// A round button that floats on the picture.
class RoundButton extends StatelessWidget {
  const RoundButton({super.key, required this.icon, required this.label, required this.onTap});
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => IconButton(
    tooltip: label,
    constraints: const BoxConstraints(minWidth: 56, minHeight: 56),
    style: IconButton.styleFrom(backgroundColor: const Color(0x8C0E1626)),
    onPressed: onTap,
    icon: Icon(icon, color: Colors.white, size: 30),
  );
}

/// A round picture of one person, drawn like the worker of the demo video. The same person always gets the same one.
class Face extends StatelessWidget {
  const Face({super.key, required this.id, this.size = 64, this.back});
  final int id;
  final double size;
  final Color? back;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CustomPaint(size: Size.square(size), painter: _FacePainter(id, back)),
  );
}

class _FacePainter extends CustomPainter {
  _FacePainter(this.id, this.back);
  final int id;
  final Color? back;

  static const skins = [Color(0xFFA56A43), Color(0xFF7D4A2B), Color(0xFFC08A5C), Color(0xFF8F5836)];
  static const helmets = [amber, Color(0xFFF7EAD0), Color(0xFF5FA3D6), Color(0xFFEE8238)];
  static const backs = [dusk, Color(0xFF2F5D86), brick, Color(0xFF3D5A54), Color(0xFF6B4E2E)];

  @override
  void paint(Canvas canvas, Size size) {
    final skin = skins[id * 7 % 4], helmet = helmets[(id * 3 + id ~/ 4) % 4], shirt = backs[(id + 2) % 5];
    final whole = Path()..addOval(Offset.zero & size);
    canvas.drawPath(whole, fill(back ?? backs[id % 5]));
    canvas.save();
    canvas.clipPath(whole);
    canvas.scale(size.width / 176);
    canvas.translate(-22, 30);
    canvas.drawPath(svg('M88 92h42v44H88z'), fill(Color.lerp(skin, ink, .18)!));
    canvas.drawPath(svg('M20 190c0-46 34-66 89-66s89 20 89 66z'), fill(shirt));
    canvas.drawPath(svg('M52 134l30-9 27 46 27-46 30 9 6 60H46z'), fill(id.isEven ? sunset : amber));
    canvas.drawPath(_head.first.$1, fill(skin));
    for (final x in const [94.0, 124.0]) {
      canvas.drawOval(Rect.fromCenter(center: Offset(x, 70), width: 8, height: 11), fill(ink));
    }
    canvas.drawPath(svg('M96 92q13 11 26 0'), line(const Color(0xFF3A1F12), 4.5));
    if (id % 5 == 3) {
      for (final x in const [94.0, 124.0]) {
        canvas.drawCircle(Offset(x, 70), 13, line(ink, 3.5));
      }
      canvas.drawLine(const Offset(107, 70), const Offset(111, 70), line(ink, 3.5));
    }
    canvas.drawPath(_helmet[0].$1, fill(helmet));
    canvas.drawPath(_helmet[1].$1, fill(Color.lerp(helmet, ink, .22)!));
    canvas.drawPath(_helmet[2].$1, fill(Color.lerp(helmet, Colors.white, .4)!));
    canvas.restore();
  }

  @override
  bool shouldRepaint(_FacePainter old) => old.id != id || old.back != back;
}
