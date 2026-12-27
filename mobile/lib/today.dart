import 'dart:math';

import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'look.dart';
import 'scene.dart';
import 'ticket.dart' show hoursOf;
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show Loaded, leave;

class TodayScreen extends StatelessWidget {
  const TodayScreen({super.key, required this.api, this.onRequests, this.onEveryone, this.corner});
  final Api api;
  final VoidCallback? onRequests, onEveryone;
  final Widget? corner;

  Future<Map<String, dynamic>> load() async {
    final answers = await Future.wait([api.get('/api/today'), api.get('/api/dangers')]);
    return {...answers[0], ...answers[1]};
  }

  Future<void> settle(BuildContext context, Map<String, dynamic> danger, Future<void> Function() again) async {
    final decision = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _DangerSheet(danger),
    );
    if (decision == null) return;
    try {
      await api.post('/api/dangers/${danger['id']}', {'decision': decision});
    } on Refused catch (refused) {
      if (refused.status == 401 && context.mounted) return leave(context, t('sign_in_again'));
    } on NotReached {
      if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Whole(child: Text(t('not_reached'), style: const TextStyle(fontSize: 18)))));
    }
    await again();
  }

  @override
  Widget build(BuildContext context) => Loaded(
    load: load,
    failed: t('not_reached'),
    corner: corner,
    show: (today, again) {
      final dangers = today['dangers'] as List, unsure = today['to_confirm'] as List;
      final numbers = {for (final one in today['numbers'] as List) one['about'] as String: one as Map<String, dynamic>};
      return ListView(
        padding: EdgeInsets.only(bottom: Dock.room(context) + 26),
        children: [
          SceneHead(title: t('on_site'), under: '${today['site']}, ${dayInWords(today['day'] as String)}', corner: corner),
          Transform.translate(
            offset: const Offset(0, -34),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final (place, one) in dangers.indexed) ...[
                    DropIn(
                      turn: place,
                      tilt: 0,
                      child: _Danger(one as Map<String, dynamic>, large: place == 0, onTap: () => settle(context, one, again)),
                    ),
                    const SizedBox(height: 10),
                  ],
                  if (unsure.isNotEmpty) ...[
                    Area(
                      color: const Color(0xFF8E1717),
                      padding: const EdgeInsets.fromLTRB(22, 14, 22, 12),
                      child: Row(
                        children: [
                          Whole(child: Text('${unsure.length}', style: heavy(48))),
                          const SizedBox(width: 16),
                          Expanded(
                            child: Whole(child: Text(t('to_confirm'), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, height: 1.25))),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 10),
                  ],
                  _Present(today, numbers['present']!),
                  const SizedBox(height: 10),
                  _Tiles([
                    _Tile(
                      color: sunset,
                      icon: Icons.mark_unread_chat_alt_rounded,
                      number: numbers['requests']!,
                      label: t('to_answer'),
                      onTap: onRequests,
                    ),
                    _Tile(color: cream, icon: Icons.handyman_rounded, number: numbers['issues']!, label: t('issues')),
                    _Tile(color: const Color(0xFFC9B8E8), icon: Icons.more_time_rounded, number: numbers['overtime']!, label: t('overtime'), hours: true),
                    if (onEveryone != null) _Everyone(today['roll_call_is_on'] == true, onEveryone!),
                  ]),
                ],
              ),
            ),
          ),
        ],
      );
    },
  );
}

/// The one thing that cannot wait.
class _Danger extends StatelessWidget {
  const _Danger(this.one, {required this.large, required this.onTap});
  final Map<String, dynamic> one;
  final bool large;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Area(
    color: alarm,
    onTap: onTap,
    padding: const EdgeInsets.fromLTRB(22, 18, 22, 20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(Icons.warning_rounded, size: large ? 54 : 38, color: const Color(0xFFFFD27A)),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Whole(child: Text(t(one['state'] == 'live' ? 'danger' : 'checking'), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: Color(0xFFFFE3B0)))),
                  Whole(child: Text((one['words']?['text'] ?? '') as String, style: heavy(large ? 30 : 22))),
                  const SizedBox(height: 4),
                  Whole(child: Text((one['told_by'] as List).join(', '), style: const TextStyle(fontSize: 17, height: 1.3))),
                ],
              ),
            ),
          ],
        ),
        if (large) ...[
          const SizedBox(height: 16),
          FilledButton.icon(
            style: FilledButton.styleFrom(backgroundColor: Colors.white, foregroundColor: alarm, minimumSize: const Size(64, 66)),
            onPressed: onTap,
            icon: const Icon(Icons.visibility_rounded, size: 30),
            label: Whole(child: Text(t('look'), textAlign: TextAlign.center, style: const TextStyle(fontSize: 23, fontWeight: FontWeight.w800))),
          ),
        ],
      ],
    ),
  );
}

class _DangerSheet extends StatelessWidget {
  const _DangerSheet(this.one);
  final Map<String, dynamic> one;

  @override
  Widget build(BuildContext context) {
    final words = one['words'] as Map<String, dynamic>?, original = (words?['original'] ?? '') as String;
    Widget choice(String decision, String label, IconData icon, Color back, Color front) => Padding(
      padding: const EdgeInsets.only(top: 12),
      child: FilledButton.icon(
        style: FilledButton.styleFrom(backgroundColor: back, foregroundColor: front, minimumSize: const Size(64, 70)),
        onPressed: () => Navigator.pop(context, decision),
        icon: Icon(icon, size: 30),
        label: Whole(child: Text(t(label))),
      ),
    );
    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(22, 0, 22, 22),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Whole(child: Text((words?['text'] ?? '') as String, style: heavy(32, alarm))),
            if (original.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Whole(child: Text(original, style: const TextStyle(fontSize: 21, color: ink, height: 1.35))),
              ),
            Padding(
              padding: const EdgeInsets.only(top: 6, bottom: 8),
              child: Whole(child: Text((one['told_by'] as List).join(', '), style: const TextStyle(fontSize: 18, color: onPaper))),
            ),
            if (one['state'] != 'live') choice('real', 'is_real', Icons.warning_rounded, alarm, Colors.white),
            choice('handled', 'settled', Icons.task_alt_rounded, ink, Colors.white),
            choice('false_alarm', 'false_alarm', Icons.do_not_disturb_on_rounded, cream, ink),
          ],
        ),
      ),
    );
  }
}

/// Who has come, as a ring with one piece for each worker, and as faces.
class _Present extends StatelessWidget {
  const _Present(this.today, this.number);
  final Map<String, dynamic> today, number;

  @override
  Widget build(BuildContext context) {
    final here = today['here'] as List, all = today['workers'] as int, values = List<int>.from(number['values'] as List);
    return Area(
      color: amber,
      padding: const EdgeInsets.fromLTRB(20, 18, 18, 16),
      child: Row(
        children: [
          SizedBox.square(
            dimension: 158,
            child: TweenAnimationBuilder(
              tween: Tween(begin: 0.0, end: 1.0),
              duration: Duration(milliseconds: calm(context) ? 0 : 900),
              curve: Curves.easeOutCubic,
              builder: (_, grown, child) => CustomPaint(painter: _Ring([for (final one in here) one['half_days'] as int], all, grown), child: child),
              child: Padding(
                padding: const EdgeInsets.all(30),
                child: FittedBox(
                  child: Column(
                    children: [
                      Whole(child: Text('${here.length}', style: heavy(64, ink).copyWith(height: 1))),
                      Whole(child: Text(t('of_all').replaceAll('{n}', '$all'), style: heavy(19, ink))),
                    ],
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(width: 18),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Whole(child: Text(t('present'), style: heavy(25, ink))),
                const SizedBox(height: 10),
                if (here.isNotEmpty)
                  LayoutBuilder(
                    builder: (context, room) {
                      const size = 46.0, step = 34.0;
                      final fits = min(here.length, max(1, ((room.maxWidth - size) / step).floor() + 1));
                      return SizedBox(
                        height: size,
                        child: Stack(
                          children: [
                            for (var i = fits - 1; i >= 0; i--)
                              Positioned(
                                left: i * step,
                                child: Container(
                                  padding: const EdgeInsets.all(2.5),
                                  decoration: const BoxDecoration(color: amber, shape: BoxShape.circle),
                                  child: Face(id: here[i]['id'] as int, size: size - 5),
                                ),
                              ),
                          ],
                        ),
                      );
                    },
                  ),
                const SizedBox(height: 8),
                if (values.length > 1)
                  Whole(child: Text(t('yesterday').replaceAll('{n}', '${values[values.length - 2]}'), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: ink))),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Ring extends CustomPainter {
  _Ring(this.came, this.all, this.grown);
  final List<int> came;
  final int all;
  final double grown;

  @override
  void paint(Canvas canvas, Size size) {
    const wide = 24.0;
    final around = Rect.fromCircle(center: size.center(Offset.zero), radius: size.width / 2 - wide / 2);
    final parts = max(all, 1), gap = parts == 1 ? 0.0 : min(.07, 1.6 / parts), each = 2 * pi / parts;
    void arc(double from, double long, Color color) => canvas.drawArc(
      around,
      from,
      long,
      false,
      Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = wide,
    );
    for (var i = 0; i < parts; i++) {
      final from = -pi / 2 + i * each + gap / 2;
      arc(from, each - gap, const Color(0x3D131C29));
      if (i >= came.length) continue;
      final seen = ((grown * parts - i).clamp(0, 1)).toDouble();
      // Half a day fills only half of the piece.
      arc(from, (each - gap) * seen * (came[i] >= 2 ? 1 : .5), ink);
    }
  }

  @override
  bool shouldRepaint(_Ring old) => old.grown != grown || old.all != all || old.came.length != came.length;
}

/// Two beside each other, or one under the other when the letters are large.
class _Tiles extends StatelessWidget {
  const _Tiles(this.tiles);
  final List<Widget> tiles;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, room) {
      final one = room.maxWidth / MediaQuery.textScalerOf(context).scale(1) < 290;
      if (one) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [for (final tile in tiles) Padding(padding: const EdgeInsets.only(bottom: 10), child: tile)],
        );
      }
      return Column(
        children: [
          for (var i = 0; i < tiles.length; i += 2)
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(child: tiles[i]),
                    if (i + 1 < tiles.length) ...[const SizedBox(width: 10), Expanded(child: tiles[i + 1])],
                  ],
                ),
              ),
            ),
        ],
      );
    },
  );
}

class _Tile extends StatelessWidget {
  const _Tile({required this.color, required this.icon, required this.number, required this.label, this.onTap, this.hours = false});
  final Color color;
  final IconData icon;
  final Map<String, dynamic> number;
  final String label;
  final VoidCallback? onTap;
  final bool hours;

  @override
  Widget build(BuildContext context) {
    final values = List<int>.from(number['values'] as List);
    String shown(int value) => hours ? hoursOf(value) : '$value';
    return Area(
      color: color,
      onTap: onTap,
      padding: const EdgeInsets.fromLTRB(20, 14, 16, 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Text(shown(values.last), style: heavy(56, ink).copyWith(height: 1.05)),
                ),
              ),
              Icon(icon, size: 40, color: ink.withValues(alpha: .82)),
            ],
          ),
          Whole(child: Text(label, style: heavy(19, ink))),
          const SizedBox(height: 10),
          if (values.length > 1) ...[
            SizedBox(height: 34, width: double.infinity, child: CustomPaint(painter: _Trend(values, color))),
            const SizedBox(height: 6),
            Whole(child: Text(t('yesterday').replaceAll('{n}', shown(values[values.length - 2])), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600, color: ink))),
          ],
        ],
      ),
    );
  }
}

/// The last days as one line that ends in today.
class _Trend extends CustomPainter {
  _Trend(this.values, this.back);
  final List<int> values;
  final Color back;

  @override
  void paint(Canvas canvas, Size size) {
    final low = values.reduce(min), high = values.reduce(max), spread = max(high - low, 1);
    Offset at(int i) => Offset(6 + i * (size.width - 14) / (values.length - 1), size.height - 6 - (values[i] - low) / spread * (size.height - 12));
    final way = Path()..moveTo(at(0).dx, at(0).dy);
    for (var i = 1; i < values.length; i++) {
      way.lineTo(at(i).dx, at(i).dy);
    }
    final under = Path.from(way)
      ..lineTo(at(values.length - 1).dx, size.height)
      ..lineTo(at(0).dx, size.height)
      ..close();
    canvas.drawPath(under, fill(const Color(0x24131C29)));
    canvas.drawPath(way, line(ink, 3.5));
    canvas.drawCircle(at(values.length - 1), 7.5, fill(back));
    canvas.drawCircle(at(values.length - 1), 5.5, fill(ink));
  }

  @override
  bool shouldRepaint(_Trend old) => old.values != values;
}

class _Everyone extends StatelessWidget {
  const _Everyone(this.on, this.onTap);
  final bool on;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Area(
    color: on ? alarm : const Color(0xFF2A3957),
    onTap: onTap,
    padding: const EdgeInsets.fromLTRB(20, 18, 16, 14),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.groups_rounded, size: 58, color: Color(0xFFFFC64D)),
        const SizedBox(height: 4),
        Whole(child: Text(t('roll_call'), style: heavy(23))),
        const SizedBox(height: 6),
        if (on) Whole(child: Text(t('roll_on'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600))),
      ],
    ),
  );
}
