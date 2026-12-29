import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'look.dart';
import 'mic.dart';
import 'my_pay.dart';
import 'my_requests.dart';
import 'scene.dart';
import 'start.dart';
import 'talk.dart';
import 'whole.dart';
import 'words.dart';

export 'my_pay.dart' show PayScreen;
export 'my_requests.dart' show RequestsScreen;

Future<void> leave(BuildContext context, String message) async {
  await Kept.forget();
  if (context.mounted) Navigator.pushAndRemoveUntil(context, MaterialPageRoute(builder: (_) => FirstScreen(message: message)), (_) => false);
}

class WorkerHome extends StatefulWidget {
  const WorkerHome({super.key, required this.api, this.name = '', this.demo = false});
  final Api api;
  final String name;

  /// In the demo a small mark says so, because nobody hears a danger that is told here.
  final bool demo;

  @override
  State<WorkerHome> createState() => _WorkerHomeState();
}

class _WorkerHomeState extends State<WorkerHome> {
  late final talk = Talk(widget.api, switchedOff: () => leave(context, t('switched_off')));
  int shown = 0;

  @override
  void dispose() {
    talk.dispose();
    super.dispose();
  }

  void go(int page) {
    talk.quiet();
    setState(() => shown = page);
  }

  Future<void> remove() async {
    final sure = await showModalBottomSheet<bool>(
      context: context,
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(22, 4, 22, 22),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (widget.name.isNotEmpty) Whole(child: Text(widget.name, textAlign: TextAlign.center, style: heavy(32, ink))),
              const SizedBox(height: 18),
              FilledButton.icon(
                style: FilledButton.styleFrom(backgroundColor: ink, foregroundColor: Colors.white),
                onPressed: () => Navigator.pop(context, true),
                icon: const Icon(Icons.phonelink_erase_rounded, size: 28),
                label: Whole(child: Text(t('sign_out'))),
              ),
            ],
          ),
        ),
      ),
    );
    if (sure != true) return;
    try {
      await widget.api.delete('/api/worker-session');
    } catch (_) {
      // The manager can still switch this phone off on the console.
    }
    if (mounted) await leave(context, '');
  }

  Widget _corner() {
    final button = RoundButton(icon: Icons.person_rounded, label: t('sign_out'), onTap: remove);
    if (!widget.demo) return button;
    return Stack(
      clipBehavior: Clip.none,
      alignment: Alignment.bottomCenter,
      children: [
        button,
        Positioned(
          bottom: -7,
          child: IgnorePointer(
            child: Container(
              // The signs above the letters need the room at the top.
              padding: const EdgeInsets.fromLTRB(8, 4, 8, 0),
              decoration: BoxDecoration(color: amber, borderRadius: BorderRadius.circular(10)),
              child: Text(t('demo'), style: heavy(14, ink)),
            ),
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final typing = MediaQuery.viewInsetsOf(context).bottom > 0;
    return Scaffold(
      body: Stack(
        children: [
          Positioned.fill(
            child: AnimatedSwitcher(
              duration: Duration(milliseconds: calm(context) ? 0 : 320),
              child: switch (shown) {
                1 => RequestsScreen(key: const ValueKey(1), api: widget.api, play: talk.play),
                2 => PayScreen(key: const ValueKey(2), api: widget.api),
                _ => TalkScreen(
                  key: const ValueKey(0),
                  talk: talk,
                  name: widget.name,
                  corner: _corner(),
                ),
              },
            ),
          ),
          if (shown != 0) const UnderTheClock(),
          if (!typing)
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              child: ListenableBuilder(
                listenable: talk,
                builder: (_, _) {
                  final size = shown == 0 ? TalkScreen.mic : 92.0;
                  return Dock(
                    size: size,
                    left: DockItem(icon: Icons.confirmation_number_rounded, label: t('my_requests'), chosen: shown == 1, onTap: () => go(shown == 1 ? 0 : 1)),
                    right: DockItem(icon: Icons.account_balance_wallet_rounded, label: t('my_pay'), chosen: shown == 2, onTap: () => go(shown == 2 ? 0 : 2)),
                    middle: LivingMic(
                      size: size,
                      state: talk.mic,
                      loudness: talk.ear.loudness,
                      label: talk.listening ? t('listening') : t('press'),
                      onTap: () => shown == 0 ? talk.press() : go(0),
                    ),
                  );
                },
              ),
            ),
        ],
      ),
    );
  }
}

/// Loads one thing from the server and shows it, or says that it could not.
class Loaded extends StatefulWidget {
  const Loaded({super.key, required this.load, required this.show, required this.failed, this.leaving = 'sign_in_again', this.corner});
  final Future<Map<String, dynamic>> Function() load;
  final Widget Function(Map<String, dynamic> found, Future<void> Function() again) show;
  final String failed;

  /// The word for whoever is not signed in any more.
  final String leaving;

  /// What stands in the upper right corner when nothing could be loaded.
  final Widget? corner;

  @override
  State<Loaded> createState() => _LoadedState();
}

class _LoadedState extends State<Loaded> {
  Map<String, dynamic>? found;
  String problem = '';
  bool lost = false;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    try {
      final answer = await widget.load();
      if (mounted) {
        setState(() {
          found = answer;
          problem = '';
          lost = false;
        });
      }
    } on NotReached {
      if (mounted) setState(() => lost = true);
    } on Refused catch (refused) {
      if (!mounted) return;
      if (refused.status == 401) return leave(context, t(widget.leaving));
      setState(() {
        problem = refused.reason;
        lost = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
    onRefresh: load,
    child: lost || problem.isNotEmpty
        ? ListView(
            padding: EdgeInsets.fromLTRB(18, MediaQuery.paddingOf(context).top + 24, 18, 18),
            children: [
              if (widget.corner != null)
                Align(
                  alignment: Alignment.topRight,
                  child: Padding(padding: const EdgeInsets.only(bottom: 14), child: widget.corner),
                ),
              Message(lost ? widget.failed : problem),
              Center(
                child: IconButton.filled(
                  tooltip: t('send_again'),
                  constraints: const BoxConstraints(minWidth: 76, minHeight: 76),
                  onPressed: load,
                  icon: const Icon(Icons.refresh_rounded, size: 42),
                ),
              ),
            ],
          )
        : found == null
        ? const Center(child: CircularProgressIndicator())
        : widget.show(found!, load),
  );
}
