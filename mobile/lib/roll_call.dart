import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'look.dart';
import 'scene.dart';
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show leave;

/// Everybody as a face: who is safe, who needs help, and who has not answered. It is started only on the console.
class RollCallScreen extends StatefulWidget {
  const RollCallScreen({super.key, required this.api});
  final Api api;

  @override
  State<RollCallScreen> createState() => _RollCallScreenState();
}

class _RollCallScreenState extends State<RollCallScreen> {
  Map<String, dynamic>? found;
  String problem = '';
  Timer? next;

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    next?.cancel();
    super.dispose();
  }

  Future<void> load() async {
    next?.cancel();
    try {
      final now = await widget.api.get('/api/roll-call');
      if (!mounted) return;
      setState(() {
        found = now;
        problem = '';
      });
    } on Refused catch (refused) {
      if (!mounted) return;
      if (refused.status == 401) return leave(context, t('sign_in_again'));
      setState(() => problem = refused.reason);
    } on NotReached {
      if (mounted) setState(() => problem = t('not_reached'));
    }
    if (mounted && (problem.isNotEmpty || found?['alert']?['on'] == true)) next = Timer(const Duration(seconds: 4), load);
  }

  @override
  Widget build(BuildContext context) {
    final alert = found?['alert'] as Map<String, dynamic>?, on = alert?['on'] == true;
    final people = [for (final one in found?['people'] as List? ?? []) one as Map<String, dynamic>];
    int count(Set<String> of) => people.where((one) => of.contains(one['status'])).length;
    final safe = count({'safe'}), help = count({'needs_help'});
    return Scaffold(
      body: ListView(
        padding: EdgeInsets.only(bottom: 24 + MediaQuery.paddingOf(context).bottom),
        children: [
          SceneHead(
            title: t('roll_call'),
            under: found == null ? '' : t(alert == null ? 'no_roll' : on ? 'roll_on' : 'roll_over'),
            height: alert == null ? 420 : 236,
            corner: RoundButton(icon: Icons.close_rounded, label: t('back'), onTap: () => Navigator.pop(context)),
          ),
          Transform.translate(
            offset: const Offset(0, -34),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (problem.isNotEmpty) Message(problem),
                  if (found == null && problem.isEmpty) const Center(child: CircularProgressIndicator()),
                  if (alert != null) ...[
                    Area(color: cream, padding: const EdgeInsets.fromLTRB(20, 14, 18, 12), child: Whole(child: Text(alert['text'] as String, style: heavy(22, ink)))),
                    const SizedBox(height: 10),
                    IntrinsicHeight(
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          _count(help, 'needs_help', alarm),
                          const SizedBox(width: 8),
                          _count(safe, 'safe', good),
                          const SizedBox(width: 8),
                          _count(people.length - help - safe, 'no_answer', _grey),
                        ],
                      ),
                    ),
                    const SizedBox(height: 10),
                    LayoutBuilder(
                      builder: (context, room) {
                        final across = (room.maxWidth / MediaQuery.textScalerOf(context).scale(118)).floor().clamp(1, 4), wide = (room.maxWidth - 8 * (across - 1)) / across - .01;
                        return Column(
                          children: [
                            for (var i = 0; i < people.length; i += across)
                              Padding(
                                padding: const EdgeInsets.only(bottom: 8),
                                child: IntrinsicHeight(
                                  child: Row(
                                    crossAxisAlignment: CrossAxisAlignment.stretch,
                                    children: [
                                      for (var at = i; at < i + across; at++) ...[
                                        if (at > i) const SizedBox(width: 8),
                                        SizedBox(width: wide, child: at < people.length ? _Person(people[at]) : null),
                                      ],
                                    ],
                                  ),
                                ),
                              ),
                          ],
                        );
                      },
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _count(int number, String label, Color color) => Expanded(
    child: Area(
      color: color,
      padding: const EdgeInsets.fromLTRB(14, 10, 10, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Whole(child: Text('$number', style: heavy(52, Colors.white).copyWith(height: 1.05))),
          Whole(child: Text(t(label), style: heavy(17, Colors.white))),
        ],
      ),
    ),
  );
}

const _grey = Color(0xFF46516A);

class _Person extends StatelessWidget {
  const _Person(this.one);
  final Map<String, dynamic> one;

  @override
  Widget build(BuildContext context) {
    final (label, icon, color) = switch (one['status'] as String) {
      'safe' => ('safe', Icons.check_circle_rounded, good),
      'needs_help' => ('needs_help', Icons.warning_rounded, alarm),
      'unclear' || 'answered' => ('unclear', Icons.help_rounded, _grey),
      'sending' || 'calling' => ('calling', Icons.phone_in_talk_rounded, _grey),
      'no_answer' || 'no_result' => ('no_answer', Icons.phone_missed_rounded, _grey),
      'busy' => ('busy', Icons.phone_paused_rounded, _grey),
      _ => ('not_called', Icons.phone_disabled_rounded, _grey),
    };
    final said = (one['said'] ?? '') as String, floor = '${one['floor'] ?? ''}';
    return Area(
      color: color,
      padding: const EdgeInsets.fromLTRB(8, 14, 8, 12),
      child: Column(
        children: [
          Face(id: one['id'] as int, size: 78),
          const SizedBox(height: 8),
          Whole(child: Text((one['name'] as String).split(' ').first, textAlign: TextAlign.center, style: heavy(20, Colors.white))),
          const SizedBox(height: 2),
          Icon(icon, size: 24, color: Colors.white),
          Whole(child: Text(t(label), textAlign: TextAlign.center, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, height: 1.2, color: Colors.white))),
          if (label == 'needs_help' && floor.isNotEmpty)
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [const Icon(Icons.stairs_rounded, size: 26, color: Colors.white), const SizedBox(width: 6), Flexible(child: Whole(child: Text(floor, style: heavy(22, Colors.white))))],
            ),
          if (label == 'needs_help' && said.isNotEmpty)
            Whole(child: Text(said, textAlign: TextAlign.center, style: const TextStyle(fontSize: 16, height: 1.25, color: Colors.white))),
        ],
      ),
    );
  }
}
