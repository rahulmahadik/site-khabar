import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'asked.dart' show AskedTop, SaidBubble;
import 'dictation.dart';
import 'look.dart';
import 'scene.dart';
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show leave;

/// One request: the answer first, and the call as a step of its own.
class AnswerScreen extends StatefulWidget {
  const AnswerScreen({super.key, required this.api, required this.request});
  final Api api;
  final Map<String, dynamic> request;

  @override
  State<AnswerScreen> createState() => _AnswerScreenState();
}

class _AnswerScreenState extends State<AnswerScreen> {
  late final dictation = Dictation(widget.api);
  Map<String, dynamic>? now;
  Timer? next;
  String problem = '';
  bool busy = false;

  static const onTheWay = {'waiting', 'sending', 'calling', 'answered'};

  String get path => '/api/requests/${widget.request['id']}';
  Map<String, dynamic>? get given => now?['answer'] as Map<String, dynamic>?;
  bool get canCall => given?['can_call'] == true && given?['pretended'] != true;
  bool get rings => onTheWay.contains(given?['call_key']);

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    next?.cancel();
    dictation.dispose();
    super.dispose();
  }

  Future<void> load({bool quiet = false}) async {
    next?.cancel();
    try {
      final found = await widget.api.get(path);
      if (!mounted) return;
      setState(() => now = found);
    } on Refused catch (refused) {
      if (!mounted) return;
      if (refused.status == 401) return leave(context, t('sign_in_again'));
      setState(() => problem = refused.reason);
    } on NotReached {
      if (!mounted) return;
      if (!quiet) setState(() => problem = t('not_reached'));
    }
    if (rings && mounted) next = Timer(const Duration(seconds: 3), () => load(quiet: true));
  }

  Future<void> send(String to, [Map<String, dynamic> body = const {}]) async {
    setState(() {
      busy = true;
      problem = '';
    });
    try {
      await widget.api.post(to, body);
      dictation.words.clear();
    } on Refused catch (refused) {
      if (refused.status == 401 && mounted) return leave(context, t('sign_in_again'));
      problem = refused.reason;
    } on NotReached {
      problem = t('unsure');
    }
    if (!mounted) return;
    await load(quiet: true);
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final answer = given, one = widget.request, name = (one['name'] ?? one['worker']) as String;
    return Scaffold(
      body: Stack(
        children: [
          Positioned.fill(child: SiteScene(part: DayPart.at(DateTime.now()), horizon: .9, houseAt: -.2)),
          const Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0x990E1626), Color(0x800E1626), Color(0xD90E1626), Color(0x800E1626)], stops: [0, .28, .44, 1])),
            ),
          ),
          SafeArea(
            bottom: false,
            child: ListView(
              padding: EdgeInsets.fromLTRB(16, 96, 16, (canCall ? 170 : 24) + MediaQuery.paddingOf(context).bottom),
              children: [
                if (answer != null) ...[
                  Center(
                    child: Ringing(on: rings, child: Face(id: (one['worker_id'] ?? 0) as int, size: 188)),
                  ),
                  const SizedBox(height: 44),
                  Whole(child: Text(name, textAlign: TextAlign.center, style: heavy(42, Colors.white))),
                  const SizedBox(height: 10),
                  Center(child: _CallChip(answer)),
                  const SizedBox(height: 26),
                ],
                if (problem.isNotEmpty) Message(problem),
                if (now == null && problem.isEmpty) const Center(child: CircularProgressIndicator()),
                if (now != null && now!['status'] == 'open') ...[_open(one), const SizedBox(height: 12)],
                if (answer != null) ..._answer(answer),
              ],
            ),
          ),
          if (canCall)
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              child: DecoratedBox(
                decoration: const BoxDecoration(
                  gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0x000E1626), night], stops: [0, .4]),
                ),
                child: Padding(
                  padding: EdgeInsets.fromLTRB(16, 26, 16, 18 + MediaQuery.paddingOf(context).bottom),
                  child: FilledButton.icon(
                    style: FilledButton.styleFrom(minimumSize: const Size(64, 78)),
                    onPressed: busy ? null : () => send('$path/call'),
                    icon: const Icon(Icons.phone_in_talk_rounded, size: 36),
                    label: Whole(child: Text(t('tell'), textAlign: TextAlign.center, style: const TextStyle(fontSize: 23))),
                  ),
                ),
              ),
            ),
          Positioned(
            left: 14,
            top: MediaQuery.paddingOf(context).top + 10,
            child: RoundButton(icon: Icons.arrow_back_rounded, label: t('back'), onTap: () => Navigator.pop(context)),
          ),
        ],
      ),
    );
  }

  Widget _open(Map<String, dynamic> one) => Area(
    color: paper,
    padding: EdgeInsets.zero,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        AskedTop(one),
        Padding(
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (one['words'] != null) ...[SaidBubble(one['words'] as Map<String, dynamic>), const SizedBox(height: 14)],
              Decide(
                dictation: dictation,
                busy: busy,
                onDecide: (decision) => send(path, {'decision': decision, 'words': dictation.words.text.trim(), 'shown': widget.request['shown'] ?? ''}),
              ),
              const SizedBox(height: 10),
              Whole(child: Text(t('calls_nobody'), textAlign: TextAlign.center, style: const TextStyle(fontSize: 17, color: onPaper))),
            ],
          ),
        ),
      ],
    ),
  );

  List<Widget> _answer(Map<String, dynamic> answer) {
    final said = answer['said'] as Map<String, dynamic>?, kind = answer['kind'] as String;
    return [
      if (said != null) ...[
        Area(
          color: amber,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Whole(child: Text(t('worker_said'), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700))),
              Whole(child: Text(said['text'] as String, style: heavy(28, ink))),
              if ((said['original'] ?? '') != '') Whole(child: Text(said['original'] as String, style: const TextStyle(fontSize: 18, height: 1.35))),
            ],
          ),
        ),
        const SizedBox(height: 12),
      ],
      Area(
        color: paper,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Icon(
                  kind == 'approved' ? Icons.check_circle_rounded : kind == 'refused' ? Icons.cancel_rounded : Icons.help_rounded,
                  size: 38,
                  color: kind == 'approved' ? good : ink,
                ),
                const SizedBox(width: 10),
                Expanded(child: Whole(child: Text(t(const {'approved': 'approved', 'refused': 'refused', 'question': 'you_asked'}[kind]!), style: heavy(26, kind == 'approved' ? good : ink)))),
              ],
            ),
            if ((answer['words'] as String).isNotEmpty) Padding(padding: const EdgeInsets.only(top: 6), child: Whole(child: Text(answer['words'] as String, style: heavy(22, ink)))),
            const SizedBox(height: 16),
            Row(
              children: [
                const Icon(Icons.volume_up_rounded, size: 28, color: brick),
                const SizedBox(width: 8),
                Expanded(child: Whole(child: Text(t('will_hear'), style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: onPaper)))),
              ],
            ),
            const SizedBox(height: 6),
            Whole(child: Text(answer['will_hear'] as String, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w600, height: 1.4, color: ink))),
          ],
        ),
      ),
      if ((answer['why_not'] as String).isNotEmpty)
        Padding(
          padding: const EdgeInsets.fromLTRB(8, 14, 8, 0),
          child: Whole(child: Text(answer['why_not'] as String, textAlign: TextAlign.center, style: const TextStyle(fontSize: 18, height: 1.35, color: onNight))),
        ),
    ];
  }
}

/// How it stands with the call. What has no short word of its own is said as on the console.
class _CallChip extends StatelessWidget {
  const _CallChip(this.answer);
  final Map<String, dynamic> answer;

  @override
  Widget build(BuildContext context) {
    final key = answer['call_key'] as String?;
    final (word, icon, back) = switch (key) {
      '' when answer['can_call'] == true => (t('not_called'), Icons.phone_disabled_rounded, const Color(0xFF2A3957)),
      'sending' || 'calling' || 'answered' => (t('calling'), Icons.phone_in_talk_rounded, amber),
      'heard' || 'asked' => (t('told'), Icons.hearing_rounded, cream),
      'no_answer' => (t('no_answer'), Icons.phone_missed_rounded, dusk),
      'busy' => (t('busy'), Icons.phone_paused_rounded, dusk),
      _ => (answer['call'] as String, Icons.phone_rounded, const Color(0xFF2A3957)),
    };
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.fromLTRB(16, 9, 20, 8),
        decoration: BoxDecoration(color: back, borderRadius: BorderRadius.circular(28)),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 28, color: inkOn(back)),
            const SizedBox(width: 10),
            Flexible(child: Whole(child: Text(word, style: heavy(21, inkOn(back))))),
          ],
        ),
      ),
    );
  }
}

/// Circles that run away from the picture while the phone rings.
class Ringing extends StatefulWidget {
  const Ringing({super.key, required this.on, required this.child});
  final bool on;
  final Widget child;

  @override
  State<Ringing> createState() => _RingingState();
}

class _RingingState extends State<Ringing> with SingleTickerProviderStateMixin {
  late final clock = AnimationController(vsync: this, duration: const Duration(seconds: 3), value: .3);

  void set() => widget.on && !calm(context) ? clock.repeat() : clock.stop();

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    set();
  }

  @override
  void didUpdateWidget(Ringing old) {
    super.didUpdateWidget(old);
    set();
  }

  @override
  void dispose() {
    clock.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => CustomPaint(painter: _Circles(clock, widget.on), child: widget.child);
}

class _Circles extends CustomPainter {
  _Circles(this.clock, this.on) : super(repaint: clock);
  final Animation<double> clock;
  final bool on;

  @override
  void paint(Canvas canvas, Size size) {
    final middle = size.center(Offset.zero), radius = size.width / 2;
    for (var ring = 0; ring < 3; ring++) {
      final away = on ? (clock.value + ring / 3) % 1 : ring * .3;
      canvas.drawCircle(middle, radius * (1.06 + away * .62), line(amber.withValues(alpha: on ? .9 * (1 - away) : .4 - ring * .13), on ? 7 : 5));
    }
  }

  @override
  bool shouldRepaint(_Circles old) => old.on != on;
}
