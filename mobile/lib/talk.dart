import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'ear.dart';
import 'look.dart';
import 'mic.dart';
import 'scene.dart';
import 'ticket.dart';
import 'whole.dart';
import 'words.dart';

/// The server takes each number once, so sending again never saves twice.
String newTurnId() {
  final random = Random.secure();
  final bytes = List.generate(16, (_) => random.nextInt(256));
  bytes[6] = bytes[6] & 0x0f | 0x40;
  bytes[8] = bytes[8] & 0x3f | 0x80;
  final hex = bytes.map((byte) => byte.toRadixString(16).padLeft(2, '0')).join();
  return [hex.substring(0, 8), hex.substring(8, 12), hex.substring(12, 16), hex.substring(16, 20), hex.substring(20)].join('-');
}

/// Something the worker said that has no answer yet.
class Unsent {
  Unsent(this.fields, this.sound, Map<String, dynamic> talk)
    : id = newTurnId(),
      saidAt = DateTime.now(),
      call = talk['call_id'] as String,
      heard = talk['line'] as String?;
  final String id;
  final Map<String, String> fields;
  final Uint8List? sound;
  final DateTime saidAt;

  /// The call it goes to, and the last line of the agent that the worker had heard. For a later line it is no answer.
  String call;
  final String? heard;

  bool get isPress => fields.containsKey('answer');

  /// A press is only worth something for the question it was given to. An older site cannot tell what the worker had heard,
  /// so there the same is true for all words.
  bool get onlyNow => isPress || heard == null;

  Map<String, String> get form => {'turn_id': id, 'waited': '${DateTime.now().difference(saidAt).inSeconds}', 'heard': ?heard, ...fields};
}

/// One talk with the agent: what was said, what the agent answered, and what is still open.
class Talk extends ChangeNotifier {
  Talk(this.api, {required this.switchedOff});
  final Api api;
  final VoidCallback switchedOff;

  final player = AudioPlayer(), typed = TextEditingController(), ear = Ear();
  Map<String, dynamic>? call;

  /// What was said and did not arrive, in the order it was said.
  final waiting = <Unsent>[];
  String problem = '';
  bool busy = false, listening = false, speaking = false, gone = false;

  /// A danger is on the screen. It stays until something else is said.
  bool danger = false;
  int playing = 0;

  bool get open => call != null && call!['ended'] != true;
  String get question => open ? call!['question'] as String : '';

  bool answersNow(Unsent one) => one.heard == call?['line'];

  /// What one press on "Send again" sends: first what was said to the line on the screen, or else the oldest.
  Unsent get next => waiting.firstWhere(answersNow, orElse: () => waiting.first);

  /// No Yes and No while something waits, or a press meant for that could answer the question. Only a danger and "are you
  /// safe?" go first: then what waits is out of sight until they are answered. If the answer itself did not arrive, it is
  /// sent again.
  bool get canAnswer => question.isNotEmpty && (waiting.isEmpty || (const {'danger', 'safe'}.contains(question) && !waiting.any(answersNow)));

  MicState get mic => busy
      ? MicState.waiting
      : listening
      ? MicState.listening
      : speaking
      ? MicState.talking
      : MicState.ready;

  /// One place for every press on the button, on whatever page it is.
  Future<void> press() async {
    if (busy) return;
    if (!open) return begin();
    return record();
  }

  @override
  void dispose() {
    gone = true;
    ear.dispose();
    player.dispose();
    typed.dispose();
    super.dispose();
  }

  void show([VoidCallback? change]) {
    change?.call();
    if (!gone) notifyListeners();
  }

  Future<void> begin() => ask(() => api.post('/api/calls'));

  /// Something new is sent at once and by itself. What waits goes one by one, each with a press.
  Future<void> send(Unsent one) async {
    // An older site would take what waits for the answer to its next question, so there only the last one is kept.
    if (one.heard == null) waiting.clear();
    if (!waiting.contains(one)) waiting.add(one);
    await ask(() => deliver(one), one);
  }

  /// The call it was said in knows if it came already. If that call is over, words go on in a new one.
  Future<Map<String, dynamic>> deliver(Unsent one) async {
    try {
      return await api.turn(one.call, one.form, one.sound);
    } on Refused catch (refused) {
      if (one.onlyNow || !const {404, 409}.contains(refused.status)) rethrow;
    }
    Map<String, dynamic>? hello;
    if (!open || one.call == call!['call_id']) {
      call = hello = await api.post('/api/calls');
      danger = false;
    }
    one.call = call!['call_id'] as String;
    try {
      final answer = await api.turn(one.call, one.form, one.sound);
      // Nothing stands or is said before the question about a danger.
      if (hello == null || answer['late'] == true || answer['question'] == 'danger') return answer;
      // The hello can bring news that is told only once.
      return {
        ...answer,
        'reply': '${hello['reply']}\n${answer['reply']}',
        'clips': [...hello['clips'] as List, ...answer['clips'] as List],
      };
    } catch (_) {
      if (hello != null) unawaited(play(List<String>.from(hello['clips'] as List)));
      rethrow;
    }
  }

  Future<void> ask(Future<Map<String, dynamic>> Function() step, [Unsent? one]) async {
    show(() {
      busy = true;
      problem = '';
    });
    try {
      final answer = await step();
      if (gone) return;
      // The agent asks its question first, and these words wait.
      final late = answer['late'] == true;
      if (!late) waiting.remove(one);
      // It had come already, in a call before this one.
      if (open && answer['call_id'] != call!['call_id']) return tellWaiting();
      final wasDanger = one?.fields['answer'] == 'yes' && danger && !late;
      call = answer;
      waiting.removeWhere((one) => one.isPress && !answersNow(one));
      tellWaiting();
      danger = question == 'danger' || answer['hurt'] == true || answer['danger'] == true || wasDanger;
      unawaited(play(List<String>.from(answer['clips'] as List)));
    } on NotReached {
      waiting.isEmpty ? problem = t('try_again') : tellWaiting();
    } on Refused catch (refused) {
      if (refused.status == 401) return switchedOff();
      final isOver = const {404, 409, 410}.contains(refused.status);
      if (isOver) {
        call = null;
        danger = false;
      }
      // It will not be taken a second time either, so it has to be said again.
      final isLost = const {410, 413, 422}.contains(refused.status) || (isOver && one != null && one.onlyNow);
      if (isLost) {
        waiting.remove(one);
        typed.text = '${one?.fields['words'] ?? ''} ${typed.text}'.trim();
      }
      problem = t(isLost || waiting.isEmpty ? 'try_again' : 'not_sent');
      if (const {410, 413, 422, 429, 503}.contains(refused.status)) problem = '$problem\n${refused.reason}';
    } finally {
      show(() => busy = false);
    }
  }

  void tellWaiting() => problem = waiting.isEmpty || canAnswer ? '' : t('not_sent');

  Future<void> play(List<String> clips) async {
    final mine = ++playing;
    try {
      for (final clip in clips) {
        if (mine != playing || gone) return;
        final done = player.onPlayerComplete.first;
        await player.play(BytesSource(base64Decode(clip), mimeType: clip.startsWith('UklG') ? 'audio/wav' : 'audio/mpeg'));
        show(() => speaking = true);
        await done.timeout(const Duration(seconds: 60));
      }
    } catch (error) {
      // The answer is on the screen too.
      debugPrint('The answer could not be played: ${error.runtimeType}');
    } finally {
      if (mine == playing) show(() => speaking = false);
    }
  }

  void quiet() {
    playing++;
    if (speaking) show(() => speaking = false);
    player.stop();
  }

  Future<void> record() async {
    if (listening) return finish();
    quiet();
    if (!await ear.start(finish)) return show(() => problem = t('allow_mic'));
    show(() {
      listening = true;
      problem = '';
    });
  }

  Future<void> finish() async {
    if (!listening) return;
    show(() => listening = false);
    final sound = await ear.stop();
    if (gone) return;
    if (sound == null) return show(() => problem = t('not_heard'));
    await send(Unsent(const {}, sound, call!));
  }

  void type() {
    final words = typed.text.trim();
    if (words.isEmpty || busy) return;
    quiet();
    typed.clear();
    send(Unsent({'words': words}, null, call!));
  }

  void answer(String word) {
    quiet();
    send(Unsent({'answer': word, 'to': question}, null, call!));
  }
}

class TalkScreen extends StatelessWidget {
  const TalkScreen({super.key, required this.talk, this.name = '', this.corner});
  final Talk talk;
  final String name;

  /// What stands in the upper right corner.
  final Widget? corner;

  static const mic = 124.0;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: talk,
    builder: (context, _) {
      final now = talk.call, part = DayPart.at(DateTime.now());
      // The site stays in view until there are tickets to read.
      final tickets = now != null && ((now['noted'] as List).isNotEmpty || (now['saved'] as List).isNotEmpty);
      final typing = MediaQuery.viewInsetsOf(context).bottom > 0;
      final slow = Duration(milliseconds: calm(context) ? 0 : 500);
      return Stack(
        children: [
          Positioned.fill(
            child: AnimatedSwitcher(
              duration: slow,
              child: talk.danger
                  ? const _Red()
                  : SiteScene(
                      key: ValueKey(tickets ? 'far' : 'near'),
                      part: part,
                      horizon: tickets ? .36 : .7,
                      worker: tickets
                          ? 0
                          : now == null
                          ? .56
                          : .46,
                    ),
            ),
          ),
          if (tickets && !talk.danger)
            const Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0x000E1626), Color(0xCC0E1626)], stops: [.1, .45]),
                ),
              ),
            ),
          SafeArea(
            bottom: false,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(
                  child: ListView(
                    // Starts at the top again, so that what was not sent is in sight.
                    key: ValueKey(talk.problem.isEmpty),
                    padding: const EdgeInsets.fromLTRB(18, 10, 18, 12),
                    children: [
                      // The button moves with the talk, so it never lies over the words.
                      Stack(
                        clipBehavior: Clip.none,
                        children: [
                          Container(
                            alignment: Alignment.topLeft,
                            padding: EdgeInsets.only(left: 4, right: corner == null ? 0 : 62, bottom: 10),
                            child: now == null ? _Hello(part, name) : _said(now['said'] as String),
                          ),
                          if (corner != null) Positioned(top: 0, right: -4, child: corner!),
                        ],
                      ),
                      // What the agent said about a danger, such as whom to call, stays in sight above the message.
                      if (now != null && talk.danger && talk.problem.isNotEmpty) _Reply(now['reply'] as String, danger: true, short: true),
                      if (talk.problem.isNotEmpty) Message(talk.problem),
                      if (talk.waiting.isNotEmpty && !talk.canAnswer && !talk.busy && !talk.listening) ...[
                        FilledButton.icon(
                          onPressed: () => talk.send(talk.next),
                          icon: const Icon(Icons.refresh_rounded, size: 28),
                          label: Whole(child: Text(t('send_again'))),
                        ),
                        _Waiting(talk.waiting),
                      ],
                      if (now != null && !(talk.danger && talk.problem.isNotEmpty)) _Reply(now['reply'] as String, danger: talk.danger),
                      if (now != null) ..._records(now),
                      if (talk.open && !talk.listening && !talk.busy) _typing(context),
                    ],
                  ),
                ),
                if (talk.canAnswer && !talk.listening && !talk.busy && !typing) _Answer(talk),
                if (!typing) ...[
                  _label(context),
                  SizedBox(height: Dock.room(context) - 24 + (mic - Dock.height) + 10),
                ],
              ],
            ),
          ),
        ],
      );
    },
  );

  Widget _said(String said) => said.isEmpty
      ? SizedBox(height: corner == null ? 0 : 54)
      : Container(
          alignment: Alignment.topRight,
          constraints: BoxConstraints(minHeight: corner == null ? 0 : 54),
          child: Container(
            padding: const EdgeInsets.fromLTRB(20, 11, 20, 9),
            decoration: const BoxDecoration(
              color: amber,
              borderRadius: BorderRadius.only(
                topLeft: Radius.circular(26),
                topRight: Radius.circular(26),
                bottomLeft: Radius.circular(26),
                bottomRight: Radius.circular(6),
              ),
            ),
            child: Whole(child: Text(said, maxLines: 4, overflow: TextOverflow.ellipsis, style: const TextStyle(color: ink, fontSize: 18, fontWeight: FontWeight.w600, height: 1.3))),
          ),
        );

  List<Widget> _records(Map<String, dynamic> now) {
    final noted = now['noted'] as List, saved = now['saved'] as List;
    var turn = 0;
    List<Widget> tickets(List<dynamic> records) => [
      for (final one in records)
        for (final shown in ticketsFor(one as Map<String, dynamic>))
          DropIn(key: ValueKey('${shown.big} ${shown.small}'), turn: turn++, tilt: turn.isEven ? .05 : -.05, child: Ticket(shown)),
    ];
    return [
      if (noted.isNotEmpty) ...[
        Padding(
          padding: const EdgeInsets.fromLTRB(4, 4, 0, 8),
          child: Whole(child: Text(t('noted'), style: heavy(22, Colors.white))),
        ),
        ...tickets(noted),
      ],
      if (saved.isNotEmpty) ...[
        Center(
          child: Padding(
            padding: const EdgeInsets.only(top: 4, bottom: 16),
            child: Stamp(t('saved')),
          ),
        ),
        ...tickets(saved),
      ],
    ];
  }

  Widget _label(BuildContext context) {
    final words = talk.busy
        ? t('wait')
        : talk.listening
        ? t('listening')
        : talk.speaking && talk.open
        ? t('speaking')
        : talk.open
        ? t('press')
        : t(talk.call == null ? 'speak' : 'again');
    final large = !talk.open && !talk.busy;
    // A question that is open already has its own words and buttons above.
    if (talk.canAnswer && talk.mic == MicState.ready) return const SizedBox(height: 14);
    return GestureDetector(
      onTap: talk.press,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 6, 20, 20),
        child: Whole(child: Text(words, textAlign: TextAlign.center, style: heavy(large ? 34 : 19, Colors.white))),
      ),
    );
  }

  Widget _typing(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 4, bottom: 4),
    child: TextField(
      controller: talk.typed,
      inputFormatters: [atMost(300)],
      style: const TextStyle(fontSize: 18, color: Colors.white),
      cursorColor: amber,
      textInputAction: TextInputAction.send,
      onSubmitted: (_) => talk.type(),
      decoration: InputDecoration(
        fillColor: const Color(0xFF2A3957),
        hint: Whole(
          child: Text(t('type_here'), style: const TextStyle(color: onNight, fontSize: 18)),
        ),
        suffixIcon: IconButton(
          constraints: const BoxConstraints(minWidth: 60, minHeight: 56),
          onPressed: () {
            FocusScope.of(context).unfocus();
            talk.type();
          },
          icon: const Icon(Icons.send, color: amber),
          tooltip: t('type_here'),
        ),
      ),
    ),
  );
}

class _Hello extends StatelessWidget {
  const _Hello(this.part, this.name);
  final DayPart part;
  final String name;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Whole(child: Text(t(part.greeting).replaceAll('{who}', name.isEmpty ? '' : ' ${name.split(' ').first}'), style: heavy(42, Colors.white))),
        const SizedBox(height: 6),
        Whole(child: Text(t('enough'), style: heavy(23, const Color(0xFFFFD27A)))),
      ],
    ),
  );
}

/// What the agent says. In a danger it is the only thing that counts.
class _Reply extends StatelessWidget {
  const _Reply(this.text, {required this.danger, this.short = false});
  final String text;
  final bool danger, short;

  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    child: danger
        ? Padding(
            padding: short ? const EdgeInsets.fromLTRB(6, 0, 6, 12) : const EdgeInsets.fromLTRB(6, 26, 6, 20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (!short) ...[
                  const Icon(Icons.warning_rounded, size: 104, color: Colors.white),
                  Whole(child: Text(t('danger'), style: heavy(52, Colors.white))),
                  const SizedBox(height: 10),
                ],
                Whole(child: Text(text, style: TextStyle(fontSize: short ? 21 : 27, fontWeight: FontWeight.w700, height: 1.3, color: Colors.white))),
              ],
            ),
          )
        : Container(
            margin: const EdgeInsets.only(bottom: 14),
            padding: const EdgeInsets.fromLTRB(22, 16, 20, 14),
            decoration: const BoxDecoration(
              color: paper,
              borderRadius: BorderRadius.only(
                topLeft: Radius.circular(6),
                topRight: Radius.circular(28),
                bottomLeft: Radius.circular(28),
                bottomRight: Radius.circular(28),
              ),
            ),
            child: Whole(child: Text(text, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w600, height: 1.32, color: ink))),
          ),
  );
}

/// What still has to be sent, in the order it was said: the typed words, or when something was spoken.
class _Waiting extends StatelessWidget {
  const _Waiting(this.all);
  final List<Unsent> all;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 10, bottom: 14),
    child: Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final one in all)
          Container(
            padding: const EdgeInsets.fromLTRB(12, 7, 16, 7),
            decoration: BoxDecoration(color: const Color(0x66000000), borderRadius: BorderRadius.circular(20)),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(one.isPress ? Icons.touch_app_rounded : one.sound == null ? Icons.keyboard_rounded : Icons.mic_rounded, size: 22, color: amber),
                const SizedBox(width: 8),
                Flexible(
                  child: Text(
                    one.isPress ? t(one.fields['answer']!) : one.fields['words'] ?? TimeOfDay.fromDateTime(one.saidAt).format(context),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600, color: Colors.white),
                  ),
                ),
              ],
            ),
          ),
      ],
    ),
  );
}

class _Answer extends StatelessWidget {
  const _Answer(this.talk);
  final Talk talk;

  void say(BuildContext context, String word) {
    if (word == 'yes' && !calm(context)) HapticFeedback.mediumImpact();
    talk.answer(word);
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(18, 2, 18, 8),
    child: Row(
      children: [
        Expanded(
          flex: 2,
          child: FilledButton(
            style: _style(talk.danger ? const Color(0xFF8E1717) : const Color(0xFF2A3957), Colors.white),
            onPressed: () => say(context, 'no'),
            child: _fit(t('no')),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          flex: 5,
          child: FilledButton(
            style: talk.danger ? _style(Colors.white, alarm) : _style(good, Colors.white),
            onPressed: () => say(context, 'yes'),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [const Icon(Icons.check_rounded, size: 42), const SizedBox(width: 8), Flexible(child: _fit(t('yes')))],
            ),
          ),
        ),
      ],
    ),
  );

  Widget _fit(String text) => FittedBox(
    fit: BoxFit.scaleDown,
    child: Text(text, style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w800, height: 1.15)),
  );

  ButtonStyle _style(Color back, Color front) => FilledButton.styleFrom(
    minimumSize: const Size(64, 78),
    backgroundColor: back,
    foregroundColor: front,
    padding: const EdgeInsets.symmetric(horizontal: 12),
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(39)),
  );
}

class _Red extends StatelessWidget {
  const _Red() : super(key: const ValueKey('danger'));

  @override
  Widget build(BuildContext context) => const DecoratedBox(
    decoration: BoxDecoration(
      gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [alarm, Color(0xFFA31C1C), Color(0xFF4A0F14)], stops: [0, .55, 1]),
    ),
    child: SizedBox.expand(),
  );
}
