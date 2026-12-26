import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'ear.dart';
import 'look.dart';
import 'mic.dart';
import 'whole.dart';
import 'words.dart';

/// The manager says a reason or a question. The words can be read and changed before anything is sent.
class Dictation extends ChangeNotifier {
  Dictation(this.api);
  final Api api;
  final ear = Ear(), words = TextEditingController();
  bool listening = false, busy = false, gone = false;
  String problem = '';

  MicState get mic => busy
      ? MicState.waiting
      : listening
      ? MicState.listening
      : MicState.ready;

  @override
  void dispose() {
    gone = true;
    ear.dispose();
    words.dispose();
    super.dispose();
  }

  void show(VoidCallback change) {
    if (gone) return;
    change();
    notifyListeners();
  }

  Future<void> press() async {
    if (busy) return;
    if (listening) return finish();
    if (!await ear.start(finish)) return show(() => problem = t('allow_mic'));
    show(() {
      listening = true;
      problem = '';
    });
  }

  Future<void> finish() async {
    if (!listening) return;
    show(() {
      listening = false;
      busy = true;
    });
    try {
      final sound = await ear.stop();
      if (gone) return;
      final heard = sound == null ? '' : await api.heard(sound);
      if (gone) return;
      if (heard.isEmpty) {
        problem = t('not_heard');
      } else {
        words.text = heard;
      }
    } on Refused catch (refused) {
      problem = refused.reason;
    } on NotReached {
      problem = t('not_reached');
    } finally {
      show(() => busy = false);
    }
  }
}

/// The words of the manager, and the three buttons that go with them.
class Decide extends StatelessWidget {
  const Decide({super.key, required this.dictation, required this.onDecide, this.busy = false});
  final Dictation dictation;
  final void Function(String decision) onDecide;
  final bool busy;

  void press(BuildContext context, String decision) {
    if (decision == 'question' && dictation.words.text.trim().isEmpty) return dictation.show(() => dictation.problem = t('reason'));
    FocusScope.of(context).unfocus();
    if (!calm(context)) HapticFeedback.mediumImpact();
    onDecide(decision);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: dictation,
    builder: (context, _) {
      final still = busy || dictation.busy || dictation.listening;
      Widget button(String decision, String label, IconData icon, Color back, Color front, {double height = 66}) => FilledButton(
        style: FilledButton.styleFrom(backgroundColor: back, foregroundColor: front, minimumSize: Size(64, height), padding: const EdgeInsets.symmetric(horizontal: 14)),
        onPressed: still ? null : () => press(context, decision),
        child: FittedBox(
          fit: BoxFit.scaleDown,
          child: Row(mainAxisSize: MainAxisSize.min, children: [Icon(icon, size: 32), const SizedBox(width: 8), Whole(child: Text(t(label)))]),
        ),
      );
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            controller: dictation.words,
            maxLength: 200,
            minLines: 1,
            maxLines: 4,
            cursorColor: ink,
            style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w600, color: ink),
            decoration: InputDecoration(
              fillColor: cream,
              counterText: '',
              hint: Whole(
                child: Text(t(dictation.listening ? 'listening' : 'reason'), style: const TextStyle(fontSize: 18, color: onPaper)),
              ),
              contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
              suffixIcon: const Icon(Icons.edit_rounded, color: onPaper),
            ),
          ),
          const SizedBox(height: 12),
          if (dictation.problem.isNotEmpty) Message(dictation.problem),
          button('approved', 'approve', Icons.check_rounded, good, Colors.white, height: 70),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(child: button('refused', 'refuse', Icons.close_rounded, ink, Colors.white)),
              const SizedBox(width: 10),
              Expanded(child: button('question', 'ask', Icons.question_mark_rounded, amber, ink)),
            ],
          ),
        ],
      );
    },
  );
}
