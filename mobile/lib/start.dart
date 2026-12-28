import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'api.dart';
import 'look.dart';
import 'manager.dart';
import 'scene.dart';
import 'whole.dart';
import 'words.dart';
import 'worker.dart';

class FirstScreen extends StatefulWidget {
  const FirstScreen({super.key, this.message = '', this.server = setServer, this.client});
  final String message, server;
  final http.Client? client;

  @override
  State<FirstScreen> createState() => _FirstScreenState();
}

class _FirstScreenState extends State<FirstScreen> {
  late String problem = widget.message;
  bool busy = false;

  void open(Widget screen) => busy ? null : Navigator.push(context, MaterialPageRoute(builder: (_) => screen));

  /// The app that comes with the address of the demo opens a demo worker at once, one who speaks the chosen language if there is one.
  /// Every other app reads the code of the manager.
  Future<void> beWorker() async {
    if (busy) return;
    if (widget.server.isEmpty) return open(const ScanScreen());
    setState(() {
      busy = true;
      problem = '';
    });
    try {
      final workers = await demoWorkers(Api(widget.server, client: widget.client));
      if (!mounted) return;
      if (workers == null || workers.isEmpty) {
        setState(() => busy = false);
        return open(const ScanScreen());
      }
      final worker = workers.firstWhere((one) => one['language'] == language, orElse: () => workers.first);
      final home = await demoHome(widget.server, worker, client: widget.client);
      if (mounted) Navigator.pushAndRemoveUntil(context, MaterialPageRoute(builder: (_) => home), (_) => false);
      return;
    } on Refused catch (refused) {
      problem = refused.reason;
    } catch (_) {
      problem = t('not_reached');
    }
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) => AnnotatedRegion(
    value: SystemUiOverlayStyle.light,
    child: Scaffold(
      body: Stack(
        children: [
          const Positioned.fill(child: SiteScene(part: DayPart.evening, horizon: .56, worker: .5, workerAt: .72, rise: .92)),
          const Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0xB30E1626), Color(0x000E1626), Color(0x000E1626), night], stops: [0, .3, .5, .62]),
              ),
            ),
          ),
          LayoutBuilder(
            builder: (context, room) => SingleChildScrollView(
              child: ConstrainedBox(
                constraints: BoxConstraints(minHeight: room.maxHeight),
                child: SafeArea(
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(18, 18, 18, 14),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Padding(padding: EdgeInsets.fromLTRB(6, 0, 6, room.maxHeight * .185), child: _title()),
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            if (problem.isNotEmpty) Message(problem),
                            IntrinsicHeight(
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  Expanded(
                                    child: _Who(label: t('i_am_worker'), color: amber, face: 1, back: brick, onTap: beWorker),
                                  ),
                                  const SizedBox(width: 12),
                                  Expanded(
                                    child: _Who(label: t('i_am_manager'), color: cream, face: 3, back: dusk, onTap: () => open(const ManagerSignIn())),
                                  ),
                                ],
                              ),
                            ),
                            if (busy) const Padding(padding: EdgeInsets.only(top: 12), child: Center(child: CircularProgressIndicator())),
                            if (widget.server.isNotEmpty)
                              Padding(
                                padding: const EdgeInsets.only(top: 12),
                                child: Center(child: RoundButton(icon: Icons.qr_code_scanner_rounded, label: t('scan'), onTap: () => open(const ScanScreen()))),
                              ),
                            const SizedBox(height: 16),
                            Wrap(
                              spacing: 8,
                              runSpacing: 8,
                              alignment: WrapAlignment.center,
                              children: [for (final code in languages) _Script(code, chosen: code == language, onTap: () => setState(() => language = code))],
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    ),
  );

  Widget _title() => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Semantics(
        header: true,
        child: FittedBox(fit: BoxFit.scaleDown, child: Text('Site Khabar', style: heavy(62, Colors.white).copyWith(height: 1.05))),
      ),
      const SizedBox(height: 8),
      AnimatedSwitcher(
        duration: Duration(milliseconds: calm(context) ? 0 : 380),
        layoutBuilder: (now, before) => Stack(alignment: Alignment.topLeft, children: [...before, ?now]),
        child: Whole(child: Text(
          t('what'),
          key: ValueKey(language),
          style: heavy(27, const Color(0xFFFFD27A)).copyWith(height: 1.3),
        )),
      ),
    ],
  );
}

/// A large button with a face on it.
class _Who extends StatelessWidget {
  const _Who({required this.label, required this.color, required this.face, required this.back, required this.onTap});
  final String label;
  final Color color, back;
  final int face;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    child: Area(
      color: color,
      onTap: onTap,
      padding: const EdgeInsets.fromLTRB(12, 14, 12, 12),
      child: Column(
        children: [
          Face(id: face, size: 92, back: back),
          const SizedBox(height: 8),
          Whole(child: Text(label, textAlign: TextAlign.center, style: heavy(22, ink))),
        ],
      ),
    ),
  );
}

class _Script extends StatelessWidget {
  const _Script(this.code, {required this.chosen, required this.onTap});
  final String code;
  final bool chosen;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    selected: chosen,
    child: Material(
      color: chosen ? amber : const Color(0xFF2A3957),
      borderRadius: BorderRadius.circular(28),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Container(
          constraints: const BoxConstraints(minHeight: 56, minWidth: 56),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [Flexible(child: Whole(child: Text(ownName(code), style: heavy(21, chosen ? ink : Colors.white))))],
          ),
        ),
      ),
    ),
  );
}

/// Reads the code that the manager shows. It works once and for ten minutes.
class ScanScreen extends StatefulWidget {
  const ScanScreen({super.key});

  @override
  State<ScanScreen> createState() => _ScanScreenState();
}

class _ScanScreenState extends State<ScanScreen> {
  bool busy = false;
  String problem = '', tried = '';

  Future<void> found(BarcodeCapture seen) async {
    final scanned = seen.barcodes.map((one) => one.rawValue ?? '').where((text) => text.isNotEmpty).firstOrNull;
    // The camera sees the same code many times.
    if (busy || scanned == null || scanned == tried) return;
    final given = readCode(scanned);
    setState(() {
      tried = scanned;
      busy = given != null;
      problem = given == null ? t('code_old') : '';
    });
    if (given == null) return;
    final api = Api(given.server);
    try {
      final added = await api.post('/api/worker-session', {'code': given.code, 'phone': phoneName});
      api.token = added['token'] as String;
      await Kept.write(api, manager: false);
      final me = added['me'] as Map;
      language = me['language'] as String;
      if (mounted) Navigator.pushAndRemoveUntil(context, MaterialPageRoute(builder: (_) => WorkerHome(api: api, name: me['name'] as String)), (_) => false);
    } on Refused {
      problem = t('code_old');
    } on NotReached {
      // The code may still be good, so the same one can be read again.
      tried = '';
      problem = t('not_reached');
    }
    if (mounted) setState(() => busy = false);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Stack(
      children: [
        Positioned.fill(
          child: busy
              ? const Center(child: CircularProgressIndicator())
              : MobileScanner(
                  onDetect: found,
                  errorBuilder: (_, _) => Stack(
                    children: [
                      const Positioned.fill(child: SiteScene(part: DayPart.evening, horizon: .9)),
                      Center(
                        child: Padding(padding: const EdgeInsets.all(24), child: Message(t('allow_camera'))),
                      ),
                    ],
                  ),
                ),
        ),
        if (!busy) const Positioned.fill(child: IgnorePointer(child: CustomPaint(painter: _Window()))),
        SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                RoundButton(icon: Icons.arrow_back_rounded, label: t('back'), onTap: () => Navigator.pop(context)),
                Expanded(
                  child: Align(
                    alignment: Alignment.bottomCenter,
                    child: SingleChildScrollView(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          if (problem.isNotEmpty) Message(problem),
                          Area(
                            color: amber,
                            child: Row(
                              children: [
                                const Icon(Icons.qr_code_scanner_rounded, size: 52, color: ink),
                                const SizedBox(width: 16),
                                Expanded(child: Whole(child: Text(t('scan'), style: heavy(22, ink).copyWith(height: 1.25)))),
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
      ],
    ),
  );
}

/// The clear part of the picture, where the code belongs.
class _Window extends CustomPainter {
  const _Window();

  @override
  void paint(Canvas canvas, Size size) {
    final frame = RRect.fromRectAndRadius(Rect.fromCenter(center: Offset(size.width / 2, size.height * .4), width: size.width * .72, height: size.width * .72), const Radius.circular(44));
    canvas.drawPath(
      Path()
        ..fillType = PathFillType.evenOdd
        ..addRect(Offset.zero & size)
        ..addRRect(frame),
      fill(const Color(0xA60E1626)),
    );
    canvas.drawRRect(frame, line(amber, 8));
  }

  @override
  bool shouldRepaint(_Window old) => false;
}
