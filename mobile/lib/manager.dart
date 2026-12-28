import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'asked.dart';
import 'dictation.dart';
import 'look.dart';
import 'mic.dart';
import 'roll_call.dart';
import 'scene.dart';
import 'today.dart';
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show WorkerHome, leave;

export 'answer.dart' show AnswerScreen;
export 'asked.dart' show AskedScreen;
export 'today.dart' show TodayScreen;

class ManagerSignIn extends StatefulWidget {
  const ManagerSignIn({super.key});

  @override
  State<ManagerSignIn> createState() => _ManagerSignInState();
}

class _ManagerSignInState extends State<ManagerSignIn> {
  final address = TextEditingController(text: setServer), password = TextEditingController();
  String problem = '';
  bool busy = false;

  @override
  void dispose() {
    address.dispose();
    password.dispose();
    super.dispose();
  }

  Future<void> signIn() async {
    final server = serverFrom(address.text);
    if (server == null) return setState(() => problem = t('address_wrong'));
    setState(() {
      busy = true;
      problem = '';
    });
    final api = Api(server);
    try {
      if (password.text.isEmpty) {
        final workers = await demoWorkers(api);
        if (workers != null) {
          if (mounted) {
            setState(() => busy = false);
            Navigator.push(context, MaterialPageRoute(builder: (_) => DemoScreen(server: server, workers: workers)));
          }
          return;
        }
      }
      final given = await api.post('/api/session', {'password': password.text});
      if (given['role'] != 'manager') {
        api.token = given['token'] as String;
        await api.delete('/api/session');
        problem = t('only_manager');
      } else {
        api.token = given['token'] as String;
        await Kept.write(api, manager: true);
        if (mounted) Navigator.pushAndRemoveUntil(context, MaterialPageRoute(builder: (_) => ManagerHome(api: api)), (_) => false);
      }
    } on Refused catch (refused) {
      problem = refused.reason;
    } on NotReached {
      problem = t('not_reached');
    }
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: LayoutBuilder(
      builder: (context, room) => SingleChildScrollView(
        child: Stack(
          children: [
            const Positioned.fill(child: SiteScene(part: DayPart.evening, horizon: .88, houseAt: .3, rise: .8)),
            const Positioned.fill(child: ColoredBox(color: Color(0x590E1626))),
            ConstrainedBox(
              constraints: BoxConstraints(minHeight: room.maxHeight, minWidth: double.infinity),
              child: SafeArea(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 14, 16, 20),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      RoundButton(icon: Icons.arrow_back_rounded, label: t('back'), onTap: () => Navigator.pop(context)),
                      const SizedBox(height: 18),
                      Area(
                        color: navy,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Row(
                              children: [
                                const Face(id: 3, size: 84, back: dusk),
                                const SizedBox(width: 16),
                                Expanded(child: Whole(child: Text(t('i_am_manager'), style: heavy(32, Colors.white)))),
                              ],
                            ),
                            const SizedBox(height: 22),
                            _field(address, t('address'), type: TextInputType.url, example: exampleServer),
                            _field(password, t('password'), hidden: true),
                            if (problem.isNotEmpty) Message(problem),
                            FilledButton(onPressed: busy ? null : signIn, child: Whole(child: Text(t(busy ? 'wait' : 'sign_in'), textAlign: TextAlign.center))),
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
    ),
  );

  Widget _field(TextEditingController controller, String label, {bool hidden = false, TextInputType? type, String? example}) => Padding(
    padding: const EdgeInsets.only(bottom: 16),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ExcludeSemantics(child: Whole(child: Text(label, style: heavy(19, const Color(0xFFFFD27A))))),
        const SizedBox(height: 6),
        Semantics(
          label: label,
          child: TextField(
            controller: controller,
            obscureText: hidden,
            keyboardType: type,
            decoration: InputDecoration(hint: example == null ? null : FittedBox(fit: BoxFit.scaleDown, alignment: Alignment.centerLeft, child: Text(example, style: const TextStyle(color: onPaper, fontSize: 18)))),
            autocorrect: false,
            enableSuggestions: false,
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w600, color: ink),
            cursorColor: ink,
            onSubmitted: hidden ? (_) => signIn() : null,
          ),
        ),
      ],
    ),
  );
}

/// The people one can be in the demo, or nothing if it is a real site.
Future<List<Map<String, dynamic>>?> demoWorkers(Api api) async {
  try {
    final about = await api.get('/api/about');
    return about['demo'] == true ? List<Map<String, dynamic>>.from(about['workers'] as List) : null;
  } on Refused catch (refused) {
    // A busy server is not a real site.
    if (refused.status == 429 || refused.status >= 500) rethrow;
    return null;
  }
}

/// The first page of the chosen worker of the demo, or of its manager if nobody is chosen.
Future<Widget> demoHome(String server, Map<String, dynamic>? worker, {http.Client? client}) async {
  final api = Api(server, client: client);
  if (worker == null) {
    await api.openDemo();
    return ManagerHome(api: api);
  }
  final added = await api.post('/api/worker-session', {'worker_id': worker['id'], 'phone': phoneName});
  api.token = added['token'] as String;
  language = worker['language'] as String;
  return WorkerHome(api: api, name: worker['name'] as String, demo: true);
}

/// In the demo nobody signs in. One chooses who to be, and nothing of it is kept on the phone.
class DemoScreen extends StatefulWidget {
  const DemoScreen({super.key, required this.server, required this.workers, this.client});
  final String server;
  final List<Map<String, dynamic>> workers;
  final http.Client? client;

  @override
  State<DemoScreen> createState() => _DemoScreenState();
}

class _DemoScreenState extends State<DemoScreen> {
  String problem = '';
  bool busy = false;

  Future<void> begin(Map<String, dynamic>? worker) async {
    if (busy) return;
    setState(() {
      busy = true;
      problem = '';
    });
    try {
      final home = await demoHome(widget.server, worker, client: widget.client);
      if (mounted) Navigator.pushAndRemoveUntil(context, MaterialPageRoute(builder: (_) => home), (_) => false);
      return;
    } on Refused catch (refused) {
      problem = refused.reason;
    } on NotReached {
      problem = t('not_reached');
    }
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Stack(
      children: [
        const Positioned.fill(child: SiteScene(part: DayPart.evening, horizon: .88, houseAt: .3, rise: .8)),
        const Positioned.fill(child: ColoredBox(color: Color(0x590E1626))),
        SafeArea(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(16, 14, 16, 20),
            children: [
              Align(
                alignment: Alignment.centerLeft,
                child: RoundButton(icon: Icons.arrow_back_rounded, label: t('back'), onTap: () => Navigator.pop(context)),
              ),
              const SizedBox(height: 18),
              if (problem.isNotEmpty) Message(problem),
              _who(3, t('i_am_manager'), '', cream, () => begin(null)),
              const SizedBox(height: 10),
              Whole(child: Text(t('i_am_worker'), style: heavy(22, Colors.white))),
              const SizedBox(height: 10),
              for (final one in widget.workers) _who(one['id'] as int, one['name'] as String, one['language_name'] as String, amber, () => begin(one)),
            ],
          ),
        ),
      ],
    ),
  );

  Widget _who(int face, String name, String under, Color color, VoidCallback onTap) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: Semantics(
      button: true,
      child: Area(
        color: color,
        onTap: busy ? null : onTap,
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 10),
        child: Row(
          children: [
            Face(id: face, size: 60),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Whole(child: Text(name, style: heavy(22, ink))),
                  if (under.isNotEmpty) Whole(child: Text(under, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600, height: 1.3))),
                ],
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

class ManagerHome extends StatefulWidget {
  const ManagerHome({super.key, required this.api});
  final Api api;

  @override
  State<ManagerHome> createState() => _ManagerHomeState();
}

class _ManagerHomeState extends State<ManagerHome> {
  late final dictation = Dictation(widget.api);
  int shown = 0;

  @override
  void dispose() {
    dictation.dispose();
    super.dispose();
  }

  void go(int page) {
    if (dictation.listening) dictation.press();
    setState(() => shown = page);
  }

  Future<void> out() async {
    try {
      await widget.api.delete('/api/session');
    } catch (_) {
      // The sign-in ends by itself on the server.
    }
    if (mounted) await leave(context, '');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Stack(
      children: [
        Positioned.fill(
          child: AnimatedSwitcher(
            duration: Duration(milliseconds: calm(context) ? 0 : 320),
            child: shown == 0
                ? TodayScreen(
                    api: widget.api,
                    onRequests: () => go(1),
                    onEveryone: () => Navigator.push(context, MaterialPageRoute(builder: (_) => RollCallScreen(api: widget.api))),
                    corner: RoundButton(icon: Icons.logout_rounded, label: t('out'), onTap: out),
                  )
                : AskedScreen(api: widget.api, dictation: dictation),
          ),
        ),
        const UnderTheClock(),
        if (MediaQuery.viewInsetsOf(context).bottom == 0) Positioned(
          left: 0,
          right: 0,
          bottom: 0,
          child: Dock(
            size: 92,
            left: DockItem(icon: Icons.foundation_rounded, label: t('today'), chosen: shown == 0, onTap: () => go(0)),
            right: DockItem(icon: Icons.mark_unread_chat_alt_rounded, label: t('requests'), chosen: shown == 1, onTap: () => go(1)),
            middle: ListenableBuilder(
              listenable: dictation,
              builder: (_, _) => LivingMic(
                size: 92,
                state: dictation.mic,
                loudness: dictation.ear.loudness,
                label: t(dictation.listening ? 'listening' : 'say_answer'),
                onTap: () => shown == 1 ? dictation.press() : go(1),
              ),
            ),
          ),
        ),
      ],
    ),
  );
}
