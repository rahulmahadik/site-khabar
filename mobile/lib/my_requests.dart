import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'look.dart';
import 'scene.dart';
import 'ticket.dart';
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show Loaded;

/// What the worker asked for, how far it is, and what the manager said to it.
class RequestsScreen extends StatelessWidget {
  const RequestsScreen({super.key, required this.api, this.play});
  final Api api;

  /// Plays the answer of the manager. Without it there is no button for it.
  final Future<void> Function(List<String> clips)? play;

  @override
  Widget build(BuildContext context) => Loaded(
    load: () => api.get('/api/me/requests'),
    failed: t('not_reached'),
    leaving: 'switched_off',
    show: (found, _) {
      final requests = found['requests'] as List;
      if (requests.isEmpty) return const _Nothing();
      return ListView(
        padding: EdgeInsets.only(bottom: Dock.room(context) + 26),
        children: [
          SceneHead(title: t('my_requests'), height: 214, houseAt: -.5),
          Transform.translate(
            offset: const Offset(0, -34),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Column(
                children: [
                  for (final (place, one) in requests.indexed)
                    DropIn(
                      turn: place < 5 ? place : 5,
                      child: Padding(
                        padding: const EdgeInsets.only(bottom: 14),
                        child: _Asked(one as Map<String, dynamic>, onListen: play == null ? null : () => listen(one['id'] as int)),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
      );
    },
  );

  Future<void> listen(int id) async {
    final answer = await api.post('/api/me/requests/$id/listen');
    await play!(List<String>.from(answer['clips'] as List));
  }
}

class _Nothing extends StatelessWidget {
  const _Nothing();

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, room) => SingleChildScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      child: Stack(
        children: [
          Positioned.fill(child: SiteScene(part: DayPart.at(DateTime.now()), horizon: .78, worker: .5, workerAt: .5)),
          ConstrainedBox(
            constraints: BoxConstraints(minHeight: room.maxHeight, minWidth: double.infinity),
            child: SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(22, 12, 22, 0),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Whole(child: Text(t('my_requests'), style: heavy(40, Colors.white))),
                    const SizedBox(height: 14),
                    Area(
                      color: paper,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Whole(child: Text(t('nothing'), style: heavy(28, ink))),
                          const SizedBox(height: 6),
                          Whole(child: Text(t('say_need'), style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w600, height: 1.35))),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    ),
  );
}

class _Asked extends StatelessWidget {
  const _Asked(this.one, {this.onListen});
  final Map<String, dynamic> one;
  final Future<void> Function()? onListen;

  static const names = {'open': 'waiting', 'approved': 'approved', 'refused': 'refused', 'paid': 'paid', 'in_check': 'in_check', 'cancelled': 'cancelled'};

  @override
  Widget build(BuildContext context) {
    final status = one['status'] as String;
    final (icon, color) = lookOf(one['topic'] as String);
    final (:big, :small) = askedFor(one);
    final answered = const ['approved', 'refused', 'paid'].contains(status), good_ = status == 'approved' || status == 'paid';
    final said = [
      for (final (label, words) in [('manager_says', one['reason'] as String), ('manager_asks', one['question'] as String)])
        if (words.isNotEmpty) (t(label), words),
    ];
    return Area(
      color: paper,
      padding: EdgeInsets.zero,
      child: Stack(
        children: [
          Positioned(
            left: 0,
            top: 0,
            bottom: 0,
            width: 78,
            child: ColoredBox(
              color: color,
              child: Padding(
                padding: const EdgeInsets.only(top: 24),
                child: Align(alignment: Alignment.topCenter, child: Icon(icon, size: 46, color: ink)),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(96, 16, 16, 18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  padding: const EdgeInsets.fromLTRB(12, 5, 14, 4),
                  decoration: BoxDecoration(color: good_ ? good : answered ? ink : cream, borderRadius: BorderRadius.circular(20)),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        good_ ? Icons.check_circle_rounded : answered ? Icons.cancel_rounded : Icons.hourglass_top_rounded,
                        size: 24,
                        color: answered ? Colors.white : ink,
                      ),
                      const SizedBox(width: 7),
                      Flexible(child: Whole(child: Text(t(names[status] ?? 'waiting'), style: heavy(18, answered ? Colors.white : ink)))),
                    ],
                  ),
                ),
                const SizedBox(height: 6),
                if (big.isNotEmpty) FittedBox(fit: BoxFit.scaleDown, child: Text(big, style: heavy(50, ink))),
                Whole(child: Text(small, style: heavy(big.isEmpty ? 26 : 20, ink))),
                Whole(child: Text(dayInWords(one['at'] as String), style: const TextStyle(fontSize: 17, color: onPaper, fontWeight: FontWeight.w600))),
                if (status != 'cancelled') ...[
                  const SizedBox(height: 14),
                  _Way(answered ? 3 : (one['seen'] == true || said.isNotEmpty) ? 2 : 1),
                ],
                for (final (label, words) in said) _Bubble(label: label, words: words, onListen: onListen),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// Sent, seen, answered.
class _Way extends StatelessWidget {
  const _Way(this.done);
  final int done;
  static const steps = ['sent', 'seen', 'answered'], letters = TextStyle(fontSize: 16, fontWeight: FontWeight.w700);

  Color color(int place) => place < done ? ink : const Color(0xFFDACDAE);

  Widget dot(int place) => Container(
    width: 28,
    height: 28,
    decoration: BoxDecoration(shape: BoxShape.circle, color: color(place)),
    child: place < done ? const Icon(Icons.check_rounded, size: 20, color: amber) : null,
  );

  Widget word(int place) => Text(t(steps[place]), style: letters.copyWith(color: place < done ? ink : onPaper));

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, room) {
      final scaler = MediaQuery.textScalerOf(context), usual = DefaultTextStyle.of(context).style;
      bool fits(String step) {
        final painter = TextPainter(text: TextSpan(text: t(step), style: usual.merge(letters)), textDirection: TextDirection.ltr, textScaler: scaler)..layout();
        final wide = painter.width;
        painter.dispose();
        return wide + 6 <= room.maxWidth / 3;
      }

      if (!steps.every(fits)) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (var place = 0; place < 3; place++) ...[
              if (place > 0) Container(width: 5, height: 9, margin: const EdgeInsets.only(left: 11.5), color: color(place)),
              Row(children: [dot(place), const SizedBox(width: 10), Expanded(child: Whole(child: word(place)))]),
            ],
          ],
        );
      }
      Widget rail(int place, bool there) => Expanded(child: Container(height: 5, color: there ? color(place) : null));
      return Row(
        children: [
          for (var place = 0; place < 3; place++)
            Expanded(
              child: Column(
                children: [
                  Row(children: [rail(place, place > 0), dot(place), rail(place + 1, place < 2)]),
                  const SizedBox(height: 4),
                  word(place),
                ],
              ),
            ),
        ],
      );
    },
  );
}

class _Bubble extends StatefulWidget {
  const _Bubble({required this.label, required this.words, this.onListen});
  final String label, words;
  final Future<void> Function()? onListen;

  @override
  State<_Bubble> createState() => _BubbleState();
}

class _BubbleState extends State<_Bubble> {
  bool playing = false, failed = false;

  Future<void> listen() async {
    setState(() {
      playing = true;
      failed = false;
    });
    try {
      await widget.onListen!();
    } on Refused {
      failed = true;
    } on NotReached {
      failed = true;
    }
    if (mounted) setState(() => playing = false);
  }

  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(top: 16),
    padding: const EdgeInsets.fromLTRB(16, 13, 12, 12),
    decoration: const BoxDecoration(
      color: navy,
      borderRadius: BorderRadius.only(
        topLeft: Radius.circular(6),
        topRight: Radius.circular(24),
        bottomLeft: Radius.circular(24),
        bottomRight: Radius.circular(24),
      ),
    ),
    child: Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Whole(child: Text(widget.label, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: Color(0xFFFFD27A)))),
              Whole(child: Text(widget.words, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w600, height: 1.3, color: Colors.white))),
              if (failed) Whole(child: Text(t('not_reached'), style: const TextStyle(fontSize: 16, height: 1.3, color: cream))),
            ],
          ),
        ),
        if (widget.onListen != null) ...[
          const SizedBox(width: 8),
          IconButton.filled(
            tooltip: t('listen'),
            constraints: const BoxConstraints(minWidth: 60, minHeight: 60),
            style: IconButton.styleFrom(backgroundColor: amber, foregroundColor: ink, disabledBackgroundColor: cream, disabledForegroundColor: ink),
            onPressed: playing ? null : listen,
            icon: Icon(playing ? Icons.graphic_eq_rounded : Icons.volume_up_rounded, size: 34),
          ),
        ],
      ],
    ),
  );
}
