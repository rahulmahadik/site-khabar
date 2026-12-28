import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:site_khabar/api.dart';
import 'package:site_khabar/dictation.dart';
import 'package:site_khabar/ear.dart';
import 'package:site_khabar/look.dart';
import 'package:site_khabar/main.dart' show home;
import 'package:site_khabar/manager.dart';
import 'package:site_khabar/mic.dart';
import 'package:site_khabar/roll_call.dart';
import 'package:site_khabar/start.dart';
import 'package:site_khabar/talk.dart';
import 'package:site_khabar/words.dart';
import 'package:site_khabar/worker.dart';

http.Response json(Object body, [int status = 200]) => http.Response.bytes(utf8.encode(jsonEncode(body)), status);

Map<String, dynamic> call({
  String question = '',
  bool ended = false,
  String said = '',
  List<Object> noted = const [],
  List<Object> saved = const [],
}) => {
  'call_id': 'c',
  'language': 'en-IN',
  'ended': ended,
  'question': question,
  'hurt': false,
  'noted': noted,
  'saved': saved,
  'to_confirm': false,
  'said': said,
  'reply': 'The line speaks',
  'clips': <String>[],
};

String? fieldOf(http.Request sent, String name) => RegExp('name="$name"[^]*?\r\n\r\n([^\r]*)').firstMatch(utf8.decode(sent.bodyBytes))?[1];

/// A site that cannot always be reached. It asks as the real one does: words from before an open question stay with the app.
class Site {
  bool reached = true, ended = false;

  /// The connection breaks again right after the hello.
  bool isLostAfterHello = false;

  /// One that does not number its lines yet.
  bool isOlder = false;
  int calls = 0;
  String line = '', question = '';
  final arrived = <String>[];

  /// What it asks after these words and in the hello, the words that end the call, and those it does not take.
  Map<String, String> asks = {};
  String hello = '', last = '-', refuses = '-';

  late final api = Api(
    'https://a.example',
    client: MockClient((request) async {
      if (!reached) throw const SocketException('no internet');
      if (request.url.path == '/api/calls') {
        line = 'hello ${++calls}';
        question = hello;
        ended = false;
        reached = !isLostAfterHello;
        return standing(reply: 'Hello $calls');
      }
      if (request.url.pathSegments[2] != 'c$calls' || ended) return json({'detail': 'This call has ended'}, 409);
      if (fieldOf(request, 'words') == refuses) return json({'detail': 'Only sample numbers'}, 422);
      if (!isOlder && fieldOf(request, 'heard') != line && question.isNotEmpty) return standing(reply: 'I ask again', late: true);
      final said = fieldOf(request, 'words') ?? fieldOf(request, 'answer')!;
      arrived.add(said);
      line = fieldOf(request, 'turn_id')!;
      question = asks[said] ?? '';
      ended = said == last;
      return standing(said: said, reply: 'I heard $said');
    }),
  );

  http.Response standing({required String reply, String said = '', bool late = false}) =>
      json({...call(question: question, ended: ended, said: said), 'call_id': 'c$calls', if (!isOlder) 'line': line, 'reply': reply, if (late) 'late': true});
}

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    await loadWords();
    FlutterSecureStorage.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('xyz.luan/audioplayers'),
      (_) async => null,
    );
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('xyz.luan/audioplayers.global'),
      (_) async => null,
    );
  });
  setUp(() => language = 'en-IN');

  Future<void> open(WidgetTester tester, Widget screen, {double width = 360, double letters = 1}) async {
    tester.view.physicalSize = Size(width * 2, 760 * 2);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        theme: look(),
        home: Builder(
          builder: (context) => MediaQuery(
            data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(letters), disableAnimations: true),
            child: screen is WorkerHome ? screen : Scaffold(body: screen),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  test('only a code of the console with a safe address is read', () {
    expect(readCode('sitekhabar://add?server=https%3A%2F%2Fsite.example&code=abc'), (server: 'https://site.example', code: 'abc'));
    for (final wrong in [
      'https://site.example',
      'sitekhabar://add?code=abc',
      'sitekhabar://add?server=https%3A%2F%2Fa.example',
      'sitekhabar://other?server=https%3A%2F%2Fa.example&code=a',
      'hello',
    ]) {
      expect(readCode(wrong), isNull, reason: wrong);
    }
    expect(serverFrom('http://site.example', allowHttp: false), isNull);
    expect(serverFrom(' site.example/login ', allowHttp: false), 'https://site.example');
  });

  test('money is written as on the console', () {
    expect([0, 90000, 1234500, 12345600, 1234567800, -200000].map(rupees), ['₹0', '₹900', '₹12,345', '₹1,23,456', '₹1,23,45,678', '-₹2,000']);
  });

  test('every number of a turn is new and one the server takes', () {
    final made = {for (var i = 0; i < 200; i++) newTurnId()};
    expect(made.length, 200);
    expect(made.every(RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$').hasMatch), isTrue);
  });

  test('a recording without a voice is not sent', () {
    expect(wasHeard(double.negativeInfinity), isFalse);
    expect(wasHeard(-60), isFalse);
    expect(wasHeard(-35), isTrue);
  });

  test('the words for every language are there', () {
    final all = jsonDecode(File('assets/words.json').readAsStringSync()) as Map;
    expect(all.length, 11);
    for (final words in all.values) {
      expect((words as Map).keys.toSet(), (all['en-IN'] as Map).keys.toSet());
    }
  });

  testWidgets('nothing of a list is seen behind the button', (tester) async {
    const nobody = SizedBox();
    for (final size in [92.0, 128.0]) {
      final button = SizedBox(key: const Key('mic'), height: size, width: size);
      await open(tester, Align(alignment: Alignment.bottomCenter, child: Dock(left: nobody, right: nobody, middle: button, size: size)));
      final dark = find.byWidgetPredicate((one) => one is ColoredBox && one.color == night && one.child == null);
      expect(tester.getTopLeft(dark).dy, lessThan(tester.getTopLeft(find.byKey(const Key('mic'))).dy));
    }
  });

  testWidgets('in the demo one chooses who to be and stays in the same copy', (tester) async {
    final sent = <http.Request>[];
    final client = MockClient((request) async {
      sent.add(request);
      if (request.url.path == '/today') return http.Response('<html>', 200, headers: {'set-cookie': 'site_khabar_visitor=copy1; Path=/; HttpOnly, other=1'});
      if (request.url.path == '/api/worker-session') {
        return http.Response(jsonEncode({'token': 'k'}), 200, headers: {'set-cookie': 'site_khabar_visitor=copy2; Path=/'});
      }
      return json(request.url.path == '/api/calls' ? call() : {'requests': <Object>[]});
    });
    final workers = [
      {'id': 1, 'name': 'Asha', 'language': 'hi-IN', 'language_name': 'Hindi'},
    ];
    await open(tester, DemoScreen(server: 'https://a.example', workers: workers, client: client));
    await tester.tap(find.text('Asha'));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(language, 'hi-IN');
    await tester.tap(find.byType(LivingMic));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(sent.last.headers, containsPair('Cookie', 'site_khabar_visitor=copy2'));
    expect(sent.last.headers, containsPair('Authorization', 'Bearer k'));
    final api = Api('https://a.example', client: client);
    await api.openDemo();
    await api.get('/api/requests');
    expect(sent.last.headers, containsPair('Cookie', 'site_khabar_visitor=copy1'));
  });

  testWidgets('I am a worker opens the demo worker of the chosen language without a code', (tester) async {
    final sent = <String>[];
    final client = MockClient((request) async {
      sent.add('${request.method} ${request.url.path} ${request.body}');
      if (request.url.path == '/api/about') {
        return json({
          'demo': true,
          'workers': [
            {'id': 1, 'name': 'Asha', 'language': 'hi-IN', 'language_name': 'Hindi'},
            {'id': 4, 'name': 'Bina', 'language': 'bn-IN', 'language_name': 'Bengali'},
          ],
        });
      }
      return json({'token': 'k'});
    });
    language = 'bn-IN';
    await open(tester, FirstScreen(server: 'https://a.example', client: client));
    await tester.tap(find.text(t('i_am_worker')));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(find.byType(WorkerHome), findsOneWidget);
    expect(find.text(t('demo')), findsOneWidget);
    expect(sent[1], allOf(startsWith('POST /api/worker-session'), contains('"worker_id":4')));
    language = 'en-IN';
  });

  test('a real site is not taken for the demo', () async {
    Api answering(http.Response answer) => Api('https://a.example', client: MockClient((_) async => answer));
    expect(await demoWorkers(answering(json({'demo': false, 'workers': <Object>[]}))), isNull);
    expect(await demoWorkers(answering(json({'detail': 'Not Found'}, 404))), isNull);
    expect(await demoWorkers(answering(json({'demo': true, 'workers': <Object>[]}))), isEmpty);
    expect(demoWorkers(answering(json({'detail': 'Too many'}, 429))), throwsA(isA<Refused>()));
  });

  testWidgets('a worker types, hears what was noted and says one yes', (tester) async {
    final sent = <http.Request>[];
    final api = Api(
      'https://a.example',
      token: 'k',
      client: MockClient((request) async {
        sent.add(request);
        if (request.url.path == '/api/calls') return json(call());
        final noted = [
          {'topic': 'attendance', 'text': 'full day today'},
        ];
        if (request.body.contains('yes')) return json(call(ended: true, saved: noted));
        return json(call(question: 'all', said: 'I worked a full day', noted: noted));
      }),
    );
    await open(tester, WorkerHome(api: api, name: 'Asha'));
    expect(find.text('Demo'), findsNothing);
    await tester.tap(find.text('Speak'));
    await tester.pumpAndSettle();
    expect(find.text('Yes'), findsNothing);
    await tester.enterText(find.byType(TextField), 'I worked a full day');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(find.text('Noted'), findsOneWidget);
    expect(find.text('Full day today'), findsOneWidget);
    await tester.tap(find.text('Yes'));
    await tester.pumpAndSettle();
    expect(find.text('Saved'), findsOneWidget);
    expect(find.text('Speak again'), findsOneWidget);
    expect(sent.every((one) => one.headers['Authorization'] == 'Bearer k'), isTrue);
    expect(sent.last.body, allOf(contains('name="to"'), contains('all')));
  });

  testWidgets('what did not arrive is never shown as told, and goes again with the same number', (tester) async {
    var broken = true;
    final numbers = <String>[];
    final api = Api(
      'https://a.example',
      client: MockClient((request) async {
        if (request.url.path == '/api/calls') return json(call());
        numbers.add(RegExp(r'name="turn_id"\r\n\r\n(\S+)').firstMatch(request.body)![1]!);
        if (broken) throw const SocketException('no internet');
        return json(call(said: 'The railing is loose'));
      }),
    );
    await open(tester, WorkerHome(api: api, name: 'Asha'));
    await tester.tap(find.text('Speak'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'The railing is loose');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(find.textContaining('NOT sent'), findsOneWidget);
    broken = false;
    await tester.tap(find.text('Send again'));
    await tester.pumpAndSettle();
    expect(find.textContaining('NOT sent'), findsNothing);
    expect(numbers.length, 2);
    expect(numbers.toSet().length, 1);
  });

  Future<void> start(WidgetTester tester, Site site) async {
    await open(tester, WorkerHome(api: site.api, name: 'Asha'));
    await tester.tap(find.text('Speak'));
    await tester.pumpAndSettle();
  }

  Future<TextEditingController> typed(WidgetTester tester) async {
    await tester.scrollUntilVisible(find.byType(TextField), 150, scrollable: find.byType(Scrollable).first);
    return tester.widget<TextField>(find.byType(TextField)).controller!;
  }

  Future<void> type(WidgetTester tester, String words) async {
    await typed(tester);
    await tester.enterText(find.byType(TextField), words);
    await tester.testTextInput.receiveAction(TextInputAction.send);
    await tester.pumpAndSettle();
  }

  Future<void> press(WidgetTester tester, String label) async {
    await tester.ensureVisible(find.text(label));
    await tester.tap(find.text(label));
    await tester.pumpAndSettle();
  }

  testWidgets('two things said without internet both arrive, one with each press', (tester) async {
    final site = Site();
    await start(tester, site);
    site.reached = false;
    await type(tester, 'The railing is loose');
    expect((await typed(tester)).text, isEmpty);
    await type(tester, 'I need cement');
    // Both can be seen in the order they were said.
    expect(tester.getTopLeft(find.text('The railing is loose')).dy, lessThanOrEqualTo(tester.getTopLeft(find.text('I need cement')).dy));
    site.reached = true;
    await press(tester, 'Send again');
    expect(site.arrived, ['The railing is loose']);
    expect(find.textContaining('NOT sent'), findsOneWidget);
    await press(tester, 'Send again');
    expect(site.arrived, ['The railing is loose', 'I need cement']);
    expect(find.textContaining('NOT sent'), findsNothing);
    expect(find.text('Send again'), findsNothing);
  });

  testWidgets('a report is not lost when a yes is pressed after it', (tester) async {
    final site = Site()
      ..asks = {'That is all': 'all'}
      ..last = 'yes';
    await start(tester, site);
    await type(tester, 'That is all');
    site.reached = false;
    await type(tester, 'The railing is loose');
    // Nobody can take the Yes for "send it".
    expect(find.text('Yes'), findsNothing);
    site.reached = true;
    site.asks['The railing is loose'] = 'all';
    await press(tester, 'Send again');
    await press(tester, 'Yes');
    expect(site.arrived, ['That is all', 'The railing is loose', 'yes']);
  });

  testWidgets('a yes that waited is not given to a newer question', (tester) async {
    final site = Site()..asks = {'That is all': 'all', 'And one more thing': 'all'};
    await start(tester, site);
    await type(tester, 'That is all');
    site.reached = false;
    await press(tester, 'Yes');
    expect(find.text('Send again'), findsOneWidget);
    site.reached = true;
    await type(tester, 'And one more thing');
    expect(site.arrived, ['That is all', 'And one more thing']);
    // The question is a new one and has its buttons. The old press is gone.
    expect(find.text('Send again'), findsNothing);
    expect(find.text('Yes'), findsOneWidget);
  });

  testWidgets('what waits stays until the question is answered', (tester) async {
    // A question about a detail has no buttons, so the app does not know that it is one.
    final site = Site()..asks = {'I need an advance': 'detail'};
    await start(tester, site);
    site.reached = false;
    await type(tester, 'I need an advance');
    await type(tester, 'Yes');
    site.reached = true;
    await press(tester, 'Send again');
    await press(tester, 'Send again');
    expect(site.arrived, ['I need an advance']);
    expect(find.text('I ask again'), findsOneWidget);
    expect(find.text('Send again'), findsOneWidget);
    // Said after the question, so it goes first, also when it had to wait as well.
    site.reached = false;
    await type(tester, '5000');
    site.reached = true;
    await press(tester, 'Send again');
    expect(site.arrived.last, '5000');
    await press(tester, 'Send again');
    expect(site.arrived.last, 'Yes');
    expect(find.text('Send again'), findsNothing);
  });

  testWidgets('a danger is asked about at once, also while something else waits', (tester) async {
    final site = Site()..asks = {'A man fell': 'danger'};
    await start(tester, site);
    site.reached = false;
    await type(tester, 'I need cement');
    site.reached = true;
    await type(tester, 'A man fell');
    expect(site.arrived, ['A man fell']);
    // Nothing else is on the red screen until the question is answered.
    expect(find.text('Send again'), findsNothing);
    expect(find.textContaining('NOT sent'), findsNothing);
    await press(tester, 'Yes');
    expect(site.arrived, ['A man fell', 'yes']);
    expect(find.textContaining('NOT sent'), findsOneWidget);
    await press(tester, 'Send again');
    expect(site.arrived, ['A man fell', 'yes', 'I need cement']);
  });

  testWidgets('an answer about a danger that did not arrive is sent again before anything else', (tester) async {
    final site = Site()..asks = {'A man fell': 'danger'};
    await start(tester, site);
    site.reached = false;
    await type(tester, 'I need cement');
    site.reached = true;
    await type(tester, 'A man fell');
    site.reached = false;
    await press(tester, 'Yes');
    expect(find.textContaining('NOT sent'), findsOneWidget);
    site.reached = true;
    await press(tester, 'Send again');
    expect(site.arrived, ['A man fell', 'yes']);
  });

  testWidgets('what waited goes on in a new call when the old one is over', (tester) async {
    final site = Site()..last = 'That is all, goodbye';
    await start(tester, site);
    site.reached = false;
    await type(tester, 'The railing is loose');
    site.reached = true;
    await type(tester, 'That is all, goodbye');
    await press(tester, 'Send again');
    expect((site.calls, site.arrived.last), (2, 'The railing is loose'));
    // The hello can bring news, so it is there too.
    expect(find.text('Hello 2\nI heard The railing is loose'), findsOneWidget);
    expect(find.text('Send again'), findsNothing);
  });

  testWidgets('no hello stands before the question about a danger that waited', (tester) async {
    final site = Site()
      ..last = 'That is all, goodbye'
      ..asks = {'A man fell': 'danger'};
    await start(tester, site);
    site.reached = false;
    await type(tester, 'A man fell');
    site.reached = true;
    await type(tester, 'That is all, goodbye');
    await press(tester, 'Send again');
    expect(site.calls, 2);
    expect(find.text('I heard A man fell'), findsOneWidget);
    expect(find.text('Yes'), findsOneWidget);
  });

  testWidgets('words that the site will never take come back to be changed', (tester) async {
    final api = Api(
      'https://a.example',
      client: MockClient((request) async => request.url.path == '/api/calls' ? json(call()) : json({'detail': 'Only sample numbers'}, 422)),
    );
    await open(tester, WorkerHome(api: api, name: 'Asha'));
    await tester.tap(find.text('Speak'));
    await tester.pumpAndSettle();
    await type(tester, 'Call me on this number');
    expect(find.textContaining('Only sample numbers'), findsOneWidget);
    expect(find.text('Send again'), findsNothing);
    expect((await typed(tester)).text, 'Call me on this number');
  });

  testWidgets('words that come back do not get lost behind others in the field', (tester) async {
    final site = Site()..refuses = 'Call me on this number';
    await start(tester, site);
    site.reached = false;
    await type(tester, 'Call me on this number');
    site.reached = true;
    await typed(tester);
    await tester.enterText(find.byType(TextField), 'about the cement');
    await tester.pumpAndSettle();
    await press(tester, 'Send again');
    expect((await typed(tester)).text, 'Call me on this number about the cement');
  });

  testWidgets('"are you safe?" has its buttons, also while something else waits', (tester) async {
    final site = Site()..last = 'That is all, goodbye';
    await start(tester, site);
    site.reached = false;
    await type(tester, 'I need cement');
    site.reached = true;
    await type(tester, 'That is all, goodbye');
    site.hello = 'safe';
    await press(tester, 'Speak again');
    expect(find.text('Send again'), findsNothing);
    await press(tester, 'Yes');
    expect(site.arrived.last, 'yes');
    await press(tester, 'Send again');
    expect(site.arrived.last, 'I need cement');
  });

  testWidgets('no message about what waits stands above "are you safe?"', (tester) async {
    final site = Site()..last = 'That is all, goodbye';
    await start(tester, site);
    site.reached = false;
    await type(tester, 'I need cement');
    site.reached = true;
    await type(tester, 'That is all, goodbye');
    site
      ..hello = 'safe'
      ..isLostAfterHello = true;
    await press(tester, 'Send again');
    // The Yes could be taken for "send it".
    expect(find.text('Yes'), findsOneWidget);
    expect(find.textContaining('NOT sent'), findsNothing);
    site.reached = true;
    await press(tester, 'Yes');
    expect(find.textContaining('NOT sent'), findsOneWidget);
    await press(tester, 'Send again');
    expect(site.arrived, ['That is all, goodbye', 'yes', 'I need cement']);
  });

  testWidgets('an older site, which cannot tell late words from an answer, gets only the last thing', (tester) async {
    final site = Site()
      ..isOlder = true
      ..asks = {'That is all': 'all'};
    await start(tester, site);
    site.reached = false;
    await type(tester, 'That is all');
    await type(tester, 'Yes');
    site.reached = true;
    await press(tester, 'Send again');
    expect(site.arrived, ['Yes']);
    expect(find.text('Send again'), findsNothing);
    // A yes from the call before is not given to the first question of a new one.
    site.reached = false;
    await type(tester, 'Yes');
    site
      ..reached = true
      ..ended = true
      ..hello = 'safe';
    await press(tester, 'Send again');
    expect(site.calls, 1);
    expect(site.arrived, ['Yes']);
    expect(find.text('Send again'), findsNothing);
  });

  for (final code in ['en-IN', 'hi-IN']) {
    testWidgets('what was not sent is in sight, also with many tickets in $code', (tester) async {
      language = code;
      final noted = [for (final topic in ['advance', 'leave', 'tools']) {'topic': topic, 'text': 'something about $topic'}];
      final api = Api(
        'https://a.example',
        client: MockClient((request) async {
          if (request.url.path == '/api/calls') return json(call(question: 'all', noted: noted));
          throw const SocketException('no internet');
        }),
      );
      await open(tester, WorkerHome(api: api, name: 'Asha'));
      await tester.tap(find.text(t('speak')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(t('yes')));
      await tester.pumpAndSettle();
      expect(find.text(t('not_sent')).hitTestable(), findsOneWidget);
      expect(find.text(t('send_again')).hitTestable(), findsOneWidget);
    });
  }

  testWidgets('whom to call in a danger stays in sight when an answer is not sent', (tester) async {
    const help = 'Call 1 1 2 now. First go to a safe place. I heard: a man fell from the roof. Shall I send the alert to the manager now?';
    final api = Api(
      'https://a.example',
      client: MockClient((request) async {
        if (request.url.path == '/api/calls') return json(call(question: 'danger')..['reply'] = help);
        throw const SocketException('no internet');
      }),
    );
    await open(tester, WorkerHome(api: api, name: 'Asha'));
    await tester.tap(find.text(t('speak')));
    await tester.pumpAndSettle();
    await tester.tap(find.text(t('yes')));
    await tester.pumpAndSettle();
    expect(find.text(help).hitTestable(), findsOneWidget);
    // The letters of the tests are about twice as wide as real ones, so only the beginning of the message has room here.
    final edge = tester.getRect(find.byType(ListView).first).bottom;
    expect(tester.getRect(find.text(help)).bottom, lessThan(edge));
    expect(tester.getRect(find.text(t('not_sent'))).top, lessThan(edge - 100));
  });

  testWidgets('a long text in Hindi is cut where the server ends it', (tester) async {
    late String arrived;
    final api = Api(
      'https://a.example',
      client: MockClient((request) async {
        if (request.url.path == '/api/calls') return json(call());
        arrived = RegExp(r'name="words"[^]*?\r\n\r\n([^\r]*)').firstMatch(utf8.decode(request.bodyBytes))![1]!;
        return arrived.runes.length > 300 ? json({'detail': <Object>[]}, 422) : json(call(said: arrived));
      }),
    );
    await open(tester, WorkerHome(api: api, name: 'Asha'));
    await tester.tap(find.text('Speak'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'की' * 250);
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(arrived, 'की' * 150);
    expect(find.textContaining('NOT sent'), findsNothing);

    final dictation = Dictation(api);
    await open(tester, Decide(dictation: dictation, onDecide: (_) {}));
    await tester.enterText(find.byType(TextField), 'की' * 150);
    expect(dictation.words.text, 'की' * 100);
  });

  testWidgets('the reason of the server is shown', (tester) async {
    var answer = json({'detail': 'This could not be heard now. Type it instead'}, 503);
    final api = Api('https://a.example', client: MockClient((request) async => request.url.path == '/api/calls' ? json(call()) : answer));
    await open(tester, AskedScreen(api: api, dictation: Dictation(api)));
    expect(find.text('This could not be heard now. Type it instead'), findsOneWidget);
    answer = http.Response('<html>Bad gateway</html>', 502);
    await tester.pumpWidget(const SizedBox());
    await open(tester, AskedScreen(api: api, dictation: Dictation(api)));
    expect(find.text(t('not_reached')), findsOneWidget);

    for (final (status, reason, line) in [(429, 'The free tries are used up', 'not_sent'), (410, 'This copy of the demo is gone', 'try_again')]) {
      answer = json({'detail': reason}, status);
      await tester.pumpWidget(const SizedBox());
      await open(tester, WorkerHome(api: api, name: 'Asha'));
      await tester.tap(find.text('Speak'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), 'The railing is loose');
      await tester.tap(find.byIcon(Icons.send));
      await tester.pumpAndSettle();
      expect(find.textContaining(t(line)), findsOneWidget);
      expect(find.textContaining(reason), findsOneWidget);
    }
  });

  testWidgets('a slow server does not keep a worker waiting for the first screen', (tester) async {
    Widget? first;
    unawaited(home(Api('https://a.example', token: 'k', client: MockClient((_) => Completer<http.Response>().future)), manager: false).then((one) => first = one));
    await tester.pump(const Duration(seconds: 10));
    expect(first, isA<WorkerHome>());
    await tester.pump(const Duration(seconds: 40));
  });

  testWidgets('without a server the manager can still sign out', (tester) async {
    final api = Api('https://a.example', token: 'k', client: MockClient((_) async => throw const SocketException('no internet')));
    await open(tester, ManagerHome(api: api));
    expect(find.text(t('not_reached')), findsOneWidget);
    await tester.tap(find.byIcon(Icons.logout_rounded));
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(find.byType(FirstScreen), findsOneWidget);
  });

  testWidgets('whoever has to leave a page is told why', (tester) async {
    final api = Api('https://a.example', token: 'k', client: MockClient((_) async => json({'detail': 'Sign in first'}, 401)));
    for (final (page, reason) in [(RequestsScreen(api: api) as Widget, 'switched_off'), (TodayScreen(api: api), 'sign_in_again')]) {
      await tester.pumpWidget(MaterialApp(theme: look(), home: Scaffold(body: page)));
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      expect(tester.widget<FirstScreen>(find.byType(FirstScreen)).message, t(reason));
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('a worker sees the reason and the question of the manager', (tester) async {
    final api = Api(
      'https://a.example',
      client: MockClient(
        (_) async => json({
          'requests': [
            {'at': '2026-12-25', 'topic': 'advance', 'status': 'refused', 'text': '2000 rupees', 'reason': 'After pay day', 'question': ''},
            {'at': '2026-12-25', 'topic': 'leave', 'status': 'open', 'text': 'two days', 'reason': '', 'question': 'From which day?'},
          ],
        }),
      ),
    );
    await open(tester, RequestsScreen(api: api));
    for (final text in ['Refused', 'The manager says', 'After pay day', 'Waiting', 'The manager asks', 'From which day?']) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
  });

  testWidgets('the pay stays closed until the PIN is right', (tester) async {
    final api = Api(
      'https://a.example',
      client: MockClient((request) async {
        final pin = (jsonDecode(request.body) as Map)['pin'];
        if (pin == '4729') {
          return json({'known': true, 'month': '2026-12-01', 'pay_day': '2027-01-07', 'earned_paise': 1234500, 'balance_paise': 1034500});
        }
        return json({'detail': 'The PIN is needed'}, 403);
      }),
    );
    await open(tester, PayScreen(api: api));
    expect(find.textContaining('₹'), findsNothing);
    await tester.enterText(find.byType(TextField), '1111');
    await tester.tap(find.byIcon(Icons.lock_open));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹'), findsNothing);
    await tester.enterText(find.byType(TextField), '4729');
    await tester.tap(find.byIcon(Icons.lock_open));
    await tester.pumpAndSettle();
    expect(find.text('₹12,345'), findsOneWidget);
    expect(find.text('7 January'), findsOneWidget);
  });

  testWidgets('the manager approves first, and only a second button calls', (tester) async {
    final sent = <String>[];
    Map<String, Object>? answer;
    final api = Api(
      'https://a.example',
      client: MockClient((request) async {
        if (request.method == 'POST') {
          sent.add(request.url.path);
          if (request.url.path.endsWith('/call')) {
            answer = {...answer!, 'can_call': false, 'call': 'Calling'};
          } else {
            answer = {
              'kind': 'approved',
              'words': 'Come on Monday',
              'will_hear': 'Approved',
              'can_call': true,
              'why_not': '',
              'pretended': false,
              'call': 'Not called',
              'tries': 0,
            };
          }
          return json({'ok': true});
        }
        return json({'id': 7, 'status': answer == null ? 'open' : 'approved', 'answer': answer});
      }),
    );
    await open(tester, AnswerScreen(api: api, request: const {'id': 7, 'what': '₹2,000 advance', 'worker': 'Asha, ID 2001', 'words': null}));
    expect(find.text('Call and tell the worker'), findsNothing);
    await tester.enterText(find.byType(TextField), 'Come on Monday');
    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    expect(sent, ['/api/requests/7']);
    await tester.tap(find.text('Call and tell the worker'));
    await tester.pumpAndSettle();
    expect(sent, ['/api/requests/7', '/api/requests/7/call']);
    expect(find.text('Call and tell the worker'), findsNothing);
    expect(find.text('Calling'), findsOneWidget);
  });

  /// The longest word of every text has to fit into the width that the text got.
  void noWordIsCut(WidgetTester tester, String where) {
    for (final text in tester.renderObjectList<RenderParagraph>(find.byType(RichText))) {
      expect(text.getMinIntrinsicWidth(double.infinity), lessThanOrEqualTo(text.size.width + 1), reason: '"${text.text.toPlainText()}" $where');
    }
  }

  for (final code in ['en-IN', 'hi-IN', 'ta-IN', 'ml-IN']) {
    testWidgets('large letters fit a small phone in $code', (tester) async {
      language = code;
      final api = Api(
        'https://a.example',
        client: MockClient(
          (_) async => json(
            call(
              question: 'danger',
              said: t('not_sent'),
              noted: [
                {'topic': 'x', 'text': t('scan')},
              ],
            ),
          ),
        ),
      );
      await open(tester, WorkerHome(api: api, name: 'Asha'), width: 320, letters: 1.5);
      await tester.tap(find.text(t('speak')));
      await tester.pumpAndSettle();
      expect(find.text(t('yes')), findsOneWidget);
      expect(tester.takeException(), isNull);
      noWordIsCut(tester, 'in the talk in $code');
    });
  }

  Map<String, dynamic> wish(int id, {String status = 'open', String question = '', int? amount, int? days}) => {
    'id': id,
    'shown': 'mark-$id',
    'topic': days == null ? 'advance' : 'leave',
    'title': 'Advance',
    'status': status,
    'what': 'something',
    'worker': 'Worker $id, ID 200$id',
    'at': '2026-12-26T04:00:00',
    'words': {'text': 'I need money for medicine, please give it today', 'original': 'दवाई के लिए पैसे चाहिए'},
    'worker_id': id,
    'name': 'Worker $id',
    'language': 'hi-IN',
    'trade': 'Mason',
    'question': question,
    'reason': '',
    'amount_paise': ?amount,
    'leave_days': ?days,
  };

  group('the requests of the manager', () {
    late List<(String, Map<String, dynamic>)> sent;
    late List<Map<String, dynamic>> asked;
    late int status;
    late Api api;
    setUp(() {
      sent = [];
      status = 200;
      asked = [wish(1, amount: 200000), wish(2, days: 3)];
      api = Api(
        'https://a.example',
        client: MockClient((request) async {
          if (status == 0 || status == 1 && request.method == 'POST') throw const SocketException('no internet');
          if (request.method == 'POST') {
            sent.add((request.url.path, jsonDecode(request.body) as Map<String, dynamic>));
            if (status != 200) return json({'detail': 'Not now'}, status);
            asked.removeWhere((one) => request.url.path.endsWith('/${one['id']}'));
            return json({'ok': true});
          }
          return json({'requests': asked});
        }),
      );
    });

    Future<void> show(WidgetTester tester) => open(tester, AskedScreen(api: api, dictation: Dictation(api)));

    testWidgets('a yes can be taken back, and is sent only after that', (tester) async {
      await show(tester);
      expect(find.text('₹2,000'), findsOneWidget);
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pumpAndSettle();
      expect(sent, isEmpty);
      expect(find.text('₹2,000'), findsNothing);
      await tester.tap(find.text('Undo'));
      await tester.pumpAndSettle();
      expect(find.text('₹2,000'), findsOneWidget);
      await tester.pump(const Duration(seconds: 10));
      expect(sent, isEmpty);
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(sent.single.$1, '/api/requests/1');
      expect(sent.single.$2['decision'], 'approved');
      expect(find.text('Call and tell the worker'), findsOneWidget);
    });

    testWidgets('to the right is yes, to the left is no, a short move is nothing', (tester) async {
      await show(tester);
      await tester.drag(find.text('₹2,000'), const Offset(60, 0));
      await tester.pumpAndSettle();
      expect(find.text('₹2,000'), findsOneWidget);
      expect(find.text('Undo'), findsNothing);
      await tester.drag(find.text('₹2,000'), const Offset(200, 0));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      await tester.drag(find.text('3'), const Offset(-200, 0));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(sent.map((one) => one.$2['decision']), ['approved', 'refused']);
      expect(find.text('Nothing is waiting for you.'), findsOneWidget);
    });

    testWidgets('leaving the page sends the decision once', (tester) async {
      await show(tester);
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump();
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10));
      expect(sent.length, 1);
    });

    testWidgets('what the server refuses comes back as a card', (tester) async {
      status = 409;
      await show(tester);
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.text('Not now'), findsOneWidget);
      expect(find.text('₹2,000'), findsOneWidget);
      expect(find.text('Call and tell the worker'), findsNothing);
    });

    testWidgets('the words come back with the card, and nothing is promised that nobody knows', (tester) async {
      status = 409;
      await show(tester);
      await tester.enterText(find.byType(TextField), 'Come on Monday');
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.text('₹2,000'), findsOneWidget);
      expect(find.text('Come on Monday'), findsOneWidget);
      status = 0;
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(find.text(t('unsure')), findsOneWidget);
      expect(find.text(t('not_reached')), findsNothing);
    });

    for (final (code, words) in [(409, 'Not now'), (1, 'unsure')]) {
      testWidgets('the message stands above its own card, also without words ($code)', (tester) async {
        await show(tester);
        status = code;
        await tester.ensureVisible(find.text('Approve'));
        await tester.tap(find.text('Approve'));
        await tester.pump();
        expect(find.text('₹2,000'), findsNothing);
        await tester.pump(const Duration(seconds: 5));
        await tester.pumpAndSettle();
        expect(find.text(words == 'unsure' ? t(words) : words), findsOneWidget);
        expect(find.text('₹2,000'), findsOneWidget);
      });
    }

    testWidgets('a newer request does not take the place of the card in front', (tester) async {
      await show(tester);
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump();
      await tester.enterText(find.byType(TextField), 'Come on Monday');
      asked.insert(0, wish(3, amount: 500000));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect([for (final (path, body) in sent) (path, body['words'])], [('/api/requests/1', ''), ('/api/requests/2', 'Come on Monday')]);
      expect(find.text('₹5,000'), findsOneWidget);
    });

    testWidgets('a question needs words', (tester) async {
      await show(tester);
      await tester.ensureVisible(find.text('Ask'));
      await tester.tap(find.text('Ask'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(sent, isEmpty);
      await tester.enterText(find.byType(TextField), 'For which day?');
      await tester.ensureVisible(find.text('Ask'));
      await tester.tap(find.text('Ask'));
      await tester.pump(const Duration(seconds: 5));
      await tester.pumpAndSettle();
      expect(sent.single.$2, {'decision': 'question', 'words': 'For which day?', 'shown': 'mark-1'});
    });
  });

  testWidgets('nobody without a clear answer is shown as safe', (tester) async {
    final states = ['needs_help', 'unclear', 'no_answer', 'busy', 'calling', 'waiting', 'failed', 'safe'];
    final api = Api(
      'https://a.example',
      client: MockClient(
        (_) async => json({
          'alert': {'text': 'Fire on floor 2', 'on': false, 'at': '2026-12-26T04:00:00'},
          'people': [for (final (i, state) in states.indexed) {'id': i + 1, 'name': 'Person$i', 'status': state, 'said': '', 'floor': null}],
        }),
      ),
    );
    await open(tester, RollCallScreen(api: api));
    expect(find.text('6'), findsOneWidget);
    expect(find.text('1'), findsNWidgets(2));
    // Once above and once at the person.
    expect(find.text('Safe'), findsNWidgets(2));
  });

  /// Every page of the app with much on it, in the chosen language.
  Map<String, Widget> fullPages() {
    final answer = {
      'kind': 'approved', 'words': 'Come on Monday', 'will_hear': t('scan'), 'can_call': true, 'why_not': t('swipe'), 'pretended': false,
      'call': 'Not called', 'call_key': '', 'tries': 0, 'said': {'text': 'All right', 'original': t('say_need')},
    };
    final api = Api(
      'https://a.example',
      client: MockClient(
        (request) async => json(switch (request.url.path) {
          '/api/me/requests' => {
            'requests': [
              {...wish(1, amount: 200000), 'text': 'x', 'seen': true, 'status': 'refused', 'reason': t('say_need')},
              {...wish(2, days: 3), 'text': 'x', 'seen': false, 'question': t('scan')},
            ],
          },
          '/api/me/pay' => {
            'known': true, 'month': '2026-12-01', 'today': '2026-12-26', 'pay_day': '2027-01-07', 'earned_paise': 123456700, 'balance_paise': 103450000,
            'days': [for (var day = 1; day < 25; day++) {'day': '2026-12-${'$day'.padLeft(2, '0')}', 'half_days': day % 7 == 0 ? 1 : 2, 'overtime_minutes': day.isEven ? 90 : 0}],
            'leave': [{'from': '2026-12-25', 'to': '2026-12-25'}],
            'advances': [{'day': '2026-12-12', 'amount_paise': 200000}],
          },
          '/api/requests' => {'requests': [wish(1, amount: 200000), wish(2, days: 3, question: t('scan')), wish(3, amount: 50000, status: 'approved')]},
          '/api/requests/1' => {'id': 1, 'status': 'approved', 'answer': answer},
          '/api/dangers' => {
            'dangers': [{'id': 1, 'state': 'live', 'hurt': false, 'words': {'text': t('not_reached'), 'original': ''}, 'told_by': ['Venkateswaran, ID 2001']}],
            'to_confirm': [1],
          },
          '/api/today' => {
            'day': '2026-12-26', 'site': 'Site 1', 'workers': 8, 'here': [{'id': 1, 'name': 'A', 'half_days': 2}], 'roll_call_is_on': true,
            'numbers': [for (final about in ['present', 'issues', 'requests', 'overtime']) {'about': about, 'values': [90, 630]}],
          },
          _ => {
            'alert': {'text': t('scan'), 'on': false, 'at': '2026-12-26T04:00:00'},
            'people': [for (final (i, state) in ['needs_help', 'unclear', 'no_answer', 'waiting', 'safe'].indexed) {'id': i + 1, 'name': 'Venkateswaran', 'status': state, 'said': t('say_need'), 'floor': '2'}],
          },
        }),
      ),
    );
    return {
      'start': FirstScreen(message: t('switched_off')),
      'sign in': const ManagerSignIn(),
      'demo': DemoScreen(server: 'https://a.example', workers: [wish(1)..addAll({'name': 'Venkateswaran', 'language_name': 'Malayalam'})]),
      'my requests': RequestsScreen(api: api, play: (_) async {}),
      'my pay': PayScreen(api: api),
      'requests': AskedScreen(api: api, dictation: Dictation(api)),
      'answer': AnswerScreen(api: api, request: wish(1, amount: 200000)),
      'roll call': RollCallScreen(api: api),
      'today': TodayScreen(api: api, onEveryone: () {}),
    };
  }

  for (final code in ['en-IN', 'hi-IN', 'mr-IN', 'bn-IN', 'gu-IN', 'pa-IN', 'od-IN', 'ta-IN', 'te-IN', 'kn-IN', 'ml-IN']) {
    testWidgets('every page fits a small phone with large letters in $code', (tester) async {
      language = code;
      final pages = fullPages();
      for (final MapEntry(key: name, value: page) in pages.entries) {
        await open(tester, page, width: 320, letters: 1.5);
        expect(tester.takeException(), isNull, reason: '$name in $code');
        noWordIsCut(tester, 'on $name in $code');
        for (var i = 0; i < 6; i++) {
          final list = find.byType(Scrollable).first;
          await tester.drag(list, const Offset(0, -500), warnIfMissed: false);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull, reason: '$name in $code, further down');
          noWordIsCut(tester, 'on $name in $code');
        }
        await tester.pumpWidget(const SizedBox());
      }
    });
  }

  testWidgets('no page stands under the clock or the bar of an iPhone', (tester) async {
    // An iPhone of 393 by 852 points with an island above and a bar below.
    const above = 59.0, below = 34.0;
    for (final MapEntry(key: name, value: page) in fullPages().entries) {
      tester.view.physicalSize = const Size(393 * 3, 852 * 3);
      tester.view.devicePixelRatio = 3;
      tester.view.padding = tester.view.viewPadding = const FakeViewPadding(top: above * 3, bottom: below * 3);
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        MaterialApp(
          theme: look(),
          home: Builder(builder: (context) => MediaQuery(data: MediaQuery.of(context).copyWith(disableAnimations: true), child: Scaffold(body: page))),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull, reason: name);
      for (final words in find.byType(Text).hitTestable().evaluate()) {
        final box = words.renderObject! as RenderBox;
        expect(box.localToGlobal(Offset.zero).dy, greaterThanOrEqualTo(above), reason: '$name: ${words.widget}');
      }
      await tester.pumpWidget(const SizedBox());
    }
  }, variant: TargetPlatformVariant.only(TargetPlatform.iOS));
}
