import 'dart:async';
import 'dart:math';

import 'package:material_ui/material_ui.dart';

import 'answer.dart';
import 'api.dart';
import 'dictation.dart';
import 'look.dart';
import 'scene.dart';
import 'ticket.dart';
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show Loaded, leave;

typedef Decided = ({Map<String, dynamic> one, String decision, String words});

/// What waits for the manager, one large card at a time.
class AskedScreen extends StatefulWidget {
  const AskedScreen({super.key, required this.api, required this.dictation});
  final Api api;
  final Dictation dictation;

  /// So long a decision can be taken back before it is sent.
  static const undoFor = Duration(seconds: 4);

  @override
  State<AskedScreen> createState() => _AskedScreenState();
}

class _AskedScreenState extends State<AskedScreen> {
  late final AppLifecycleListener life;
  Timer? timer;
  Decided? waits, sent;
  final away = <int>{};

  /// The card in front. It stays there when newer requests come in.
  int? top;
  String problem = '';
  Future<void> Function()? again;

  @override
  void initState() {
    super.initState();
    // Whoever leaves the app has decided. Only the way back is gone.
    life = AppLifecycleListener(onHide: send);
  }

  @override
  void dispose() {
    life.dispose();
    send();
    super.dispose();
  }

  void decide(Map<String, dynamic> one, String decision) {
    send();
    setState(() {
      waits = (one: one, decision: decision, words: widget.dictation.words.text.trim());
      sent = null;
      problem = '';
      away.add(one['id'] as int);
      widget.dictation.words.clear();
    });
    timer = Timer(AskedScreen.undoFor, send);
  }

  void undo() {
    timer?.cancel();
    setState(() {
      top = waits!.one['id'] as int;
      away.remove(top);
      widget.dictation.words.text = waits!.words;
      waits = null;
    });
  }

  Future<void> send() async {
    timer?.cancel();
    final now = waits;
    if (now == null) return;
    waits = null;
    final id = now.one['id'] as int;
    var trouble = '';
    try {
      await widget.api.post('/api/requests/$id', {'decision': now.decision, 'words': now.words, 'shown': now.one['shown'] ?? ''});
      if (mounted) setState(() => sent = now);
    } on Refused catch (refused) {
      if (refused.status == 401 && mounted) return leave(context, t('sign_in_again'));
      trouble = refused.reason;
    } on NotReached {
      trouble = t('unsure');
    }
    if (!mounted) return;
    setState(() => problem = trouble);
    await again?.call();
    if (!mounted) return;
    final mine = widget.dictation;
    setState(() {
      away.remove(id);
      // What is typed by now belongs to the next card, so that one stays.
      if (trouble.isEmpty || mine.words.text.isNotEmpty || mine.listening || mine.busy) return;
      // The message and the words belong to this card only, so it comes back to the front with them.
      top = id;
      mine.words.text = now.words;
    });
  }

  Future<void> tell(Map<String, dynamic> one) async {
    await Navigator.push(context, MaterialPageRoute(builder: (_) => AnswerScreen(api: widget.api, request: one)));
    if (!mounted) return;
    setState(() => sent = null);
    await again?.call();
  }

  @override
  Widget build(BuildContext context) => Loaded(
    load: () => widget.api.get('/api/requests'),
    failed: problem == t('unsure') ? problem : t('not_reached'),
    show: (found, load) {
      again = load;
      final all = [for (final one in found['requests'] as List) if (!away.contains(one['id'])) one as Map<String, dynamic>];
      bool asked(Map<String, dynamic> one) => ((one['question'] ?? '') as String).isNotEmpty;
      final open = all.where((one) => one['status'] == 'open'), toPay = all.where((one) => one['status'] == 'approved');
      final cards = [...open.where((one) => !asked(one)), ...open.where(asked)];
      final place = cards.indexWhere((one) => one['id'] == top);
      if (place > 0) cards.insert(0, cards.removeAt(place));
      top = cards.firstOrNull?['id'] as int?;
      return Stack(
        children: [
          ListView(
            padding: EdgeInsets.only(bottom: Dock.room(context) + 26),
            children: [
              SceneHead(title: t('requests'), under: cards.isEmpty ? '' : '${t('to_answer')}: ${cards.length}', height: 150, houseAt: -.5, rise: .5),
              Transform.translate(
                offset: const Offset(0, -34),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (problem.isNotEmpty) Message(problem),
                      if (cards.isEmpty)
                        const _AllDone()
                      else
                        _Swipe(
                          key: ValueKey(cards.first['id']),
                          behind: cards.length - 1,
                          onDecide: (decision) => decide(cards.first, decision),
                          child: _Card(cards.first, dictation: widget.dictation, onDecide: (decision) => decide(cards.first, decision), onTell: asked(cards.first) ? () => tell(cards.first) : null),
                        ),
                      if (cards.isNotEmpty)
                        Padding(
                          padding: const EdgeInsets.fromLTRB(10, 14, 10, 4),
                          child: Whole(child: Text('${t('swipe')}. ${t('calls_nobody')}', textAlign: TextAlign.center, style: const TextStyle(fontSize: 17, height: 1.35, color: onNight))),
                        ),
                      if (toPay.isNotEmpty) ...[
                        Padding(padding: const EdgeInsets.fromLTRB(8, 18, 8, 10), child: Whole(child: Text(t('not_paid'), style: heavy(22, Colors.white)))),
                        for (final one in toPay) Padding(padding: const EdgeInsets.only(bottom: 10), child: _ToPay(one, onTap: () => tell(one))),
                      ],
                    ],
                  ),
                ),
              ),
            ],
          ),
          if ((waits ?? sent) case final Decided done)
            Positioned(
              left: 12,
              right: 12,
              top: MediaQuery.paddingOf(context).top + 8,
              child: _Done(done, onUndo: waits == null ? null : undo, onTell: () => tell(done.one)),
            ),
        ],
      );
    },
  );
}

/// The card follows the finger. Far enough to the right is a yes, far enough to the left a no.
class _Swipe extends StatefulWidget {
  const _Swipe({super.key, required this.child, required this.behind, required this.onDecide});
  final Widget child;
  final int behind;
  final void Function(String decision) onDecide;

  @override
  State<_Swipe> createState() => _SwipeState();
}

class _SwipeState extends State<_Swipe> with SingleTickerProviderStateMixin {
  late final place = AnimationController.unbounded(vsync: this);
  static const far = 120.0;

  @override
  void dispose() {
    place.dispose();
    super.dispose();
  }

  Future<void> letGo(DragEndDetails end) async {
    final fast = end.primaryVelocity ?? 0, now = place.value;
    final chosen = now.abs() > far || (now.abs() > 50 && fast.abs() > 900 && fast.sign == now.sign);
    final quick = Duration(milliseconds: calm(context) ? 0 : 220);
    if (!chosen) return place.animateTo(0, duration: quick, curve: Curves.easeOutBack);
    await place.animateTo(now.sign * MediaQuery.sizeOf(context).width * 1.3, duration: quick, curve: Curves.easeIn);
    if (mounted) widget.onDecide(now > 0 ? 'approved' : 'refused');
  }

  @override
  Widget build(BuildContext context) => Stack(
    children: [
      for (var i = min(widget.behind, 2); i > 0; i--)
        Positioned(
          left: 14.0 * i,
          right: 14.0 * i,
          bottom: 0,
          height: 90,
          child: DecoratedBox(
            decoration: BoxDecoration(color: Color.lerp(cream, night, .28 * i), borderRadius: BorderRadius.circular(34)),
          ),
        ),
      Padding(
        padding: EdgeInsets.only(bottom: 11.0 * min(widget.behind, 2)),
        child: GestureDetector(
          onHorizontalDragUpdate: (move) => place.value += move.delta.dx,
          onHorizontalDragEnd: letGo,
          child: AnimatedBuilder(
            animation: place,
            child: widget.child,
            builder: (_, child) {
              final sure = (place.value.abs() / far).clamp(0.0, 1.0), yes = place.value > 0;
              return Transform.translate(
                offset: Offset(place.value, 0),
                child: Transform.rotate(
                  angle: calm(context) ? 0 : place.value / 2600,
                  child: Stack(
                    children: [
                      child!,
                      if (sure > .08)
                        Positioned.fill(
                          child: IgnorePointer(
                            child: DecoratedBox(
                              decoration: BoxDecoration(color: (yes ? good : ink).withValues(alpha: sure * .88), borderRadius: BorderRadius.circular(34)),
                              child: Center(child: Icon(yes ? Icons.check_rounded : Icons.close_rounded, size: 90 + 60 * sure, color: Colors.white)),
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
    ],
  );
}

class _Card extends StatelessWidget {
  const _Card(this.one, {required this.dictation, required this.onDecide, this.onTell});
  final Map<String, dynamic> one;
  final Dictation dictation;
  final void Function(String decision) onDecide;
  final VoidCallback? onTell;

  @override
  Widget build(BuildContext context) => Area(
    color: paper,
    padding: EdgeInsets.zero,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        AskedTop(one),
        Padding(
          padding: const EdgeInsets.fromLTRB(14, 14, 14, 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (one['words'] != null) ...[SaidBubble(one['words'] as Map<String, dynamic>), const SizedBox(height: 10)],
              if (onTell != null) ...[
                Whole(child: Text(t('you_asked'), style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: onPaper))),
                Whole(child: Text(one['question'] as String, style: heavy(21, ink))),
                const SizedBox(height: 10),
                FilledButton.icon(
                  style: FilledButton.styleFrom(backgroundColor: navy, foregroundColor: Colors.white),
                  onPressed: onTell,
                  icon: const Icon(Icons.phone_in_talk_rounded, size: 30),
                  label: Whole(child: Text(t('tell'))),
                ),
                const SizedBox(height: 14),
              ],
              Decide(dictation: dictation, onDecide: onDecide),
            ],
          ),
        ),
      ],
    ),
  );
}

/// Who asks, and for how much.
class AskedTop extends StatelessWidget {
  const AskedTop(this.one, {super.key});
  final Map<String, dynamic> one;

  @override
  Widget build(BuildContext context) {
    final (icon, color) = lookOf((one['topic'] ?? '') as String);
    final (:big, :small) = askedFor(one);
    return ColoredBox(
      color: color,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(18, 12, 18, 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Face(id: (one['worker_id'] ?? 0) as int, size: 88),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Whole(child: Text(one['worker'] as String, style: heavy(20, ink))),
                      if (big.isNotEmpty) FittedBox(fit: BoxFit.scaleDown, child: Text(big, style: heavy(60, ink).copyWith(height: 1.05))),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 4),
            Row(
              children: [
                Icon(icon, size: 34, color: ink),
                const SizedBox(width: 10),
                Expanded(child: Whole(child: Text(small, style: heavy(big.isEmpty ? 28 : 23, ink)))),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// The worker's own words, and under them what was really said if that was another language.
class SaidBubble extends StatelessWidget {
  const SaidBubble(this.words, {super.key});
  final Map<String, dynamic> words;

  @override
  Widget build(BuildContext context) {
    final original = (words['original'] ?? '') as String;
    return Container(
      padding: const EdgeInsets.fromLTRB(18, 14, 16, 12),
      decoration: const BoxDecoration(
        color: navy,
        borderRadius: BorderRadius.only(
          topLeft: Radius.circular(6),
          topRight: Radius.circular(26),
          bottomLeft: Radius.circular(26),
          bottomRight: Radius.circular(26),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Whole(child: Text(words['text'] as String, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w700, height: 1.3, color: Colors.white))),
          if (original.isNotEmpty) ...[
            const SizedBox(height: 4),
            Whole(child: Text(original, style: const TextStyle(fontSize: 18, height: 1.35, color: Color(0xFFFFE0A3)))),
          ],
        ],
      ),
    );
  }
}

class _ToPay extends StatelessWidget {
  const _ToPay(this.one, {required this.onTap});
  final Map<String, dynamic> one;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Area(
    color: navy,
    onTap: onTap,
    padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
    child: Row(
      children: [
        Face(id: one['worker_id'] as int, size: 60),
        const SizedBox(width: 14),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Whole(child: Text(askedFor(one).big, style: heavy(32, const Color(0xFFFFD27A)))),
              Whole(child: Text(one['worker'] as String, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600, height: 1.25))),
            ],
          ),
        ),
        const Icon(Icons.chevron_right_rounded, size: 38),
      ],
    ),
  );
}

class _AllDone extends StatelessWidget {
  const _AllDone();

  @override
  Widget build(BuildContext context) => Area(
    color: paper,
    child: Column(
      children: [
        const Face(id: 1, size: 150, back: sunset),
        const SizedBox(height: 14),
        Whole(child: Text(t('none_waiting'), textAlign: TextAlign.center, style: heavy(28, ink))),
      ],
    ),
  );
}

/// First the way back, and after it was sent the call as a step of its own.
class _Done extends StatelessWidget {
  const _Done(this.done, {this.onUndo, required this.onTell});
  final Decided done;
  final VoidCallback? onUndo;
  final VoidCallback onTell;

  @override
  Widget build(BuildContext context) {
    final yes = done.decision == 'approved';
    final label = {'approved': 'approved', 'refused': 'refused', 'question': 'you_asked'}[done.decision]!;
    return Semantics(
      liveRegion: true,
      child: Area(
        color: yes ? good : dusk,
        padding: const EdgeInsets.fromLTRB(18, 12, 12, 12),
        child: Row(
          children: [
            Icon(yes ? Icons.check_circle_rounded : done.decision == 'refused' ? Icons.cancel_rounded : Icons.help_rounded, size: 36),
            const SizedBox(width: 10),
            Expanded(child: Whole(child: Text(t(label), style: heavy(21)))),
            Expanded(
              flex: onUndo == null ? 2 : 1,
              child: FilledButton.icon(
                style: FilledButton.styleFrom(backgroundColor: Colors.white, foregroundColor: ink, minimumSize: const Size(64, 58), textStyle: null),
                onPressed: onUndo ?? onTell,
                icon: Icon(onUndo == null ? Icons.phone_in_talk_rounded : Icons.undo_rounded, size: 28),
                label: Whole(child: Text(t(onUndo == null ? 'tell' : 'undo'), textAlign: TextAlign.center, style: const TextStyle(fontSize: 18))),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
