import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

/// The address of the server, asked for on the first start. `--dart-define=SERVER=...` fills it in.
const setServer = String.fromEnvironment('SERVER'), exampleServer = 'https://site.example';

/// The server refused, with a reason that can be shown.
class Refused implements Exception {
  Refused(this.status, this.reason);
  final int status;
  final String reason;
}

/// Nobody knows if it arrived.
class NotReached implements Exception {}

/// Reads the code of the page "Add a phone". Only a server with https is taken, except while I test.
({String server, String code})? readCode(String scanned) {
  final link = Uri.tryParse(scanned);
  if (link == null || link.scheme != 'sitekhabar' || link.host != 'add') return null;
  final server = serverFrom(link.queryParameters['server'] ?? ''), code = link.queryParameters['code'] ?? '';
  return server == null || code.isEmpty ? null : (server: server, code: code);
}

String? serverFrom(String typed, {bool allowHttp = kDebugMode}) {
  final text = typed.trim();
  final link = Uri.tryParse(text.contains('://') ? text : 'https://$text');
  if (link == null || link.host.isEmpty || !(link.scheme == 'https' || (allowHttp && link.scheme == 'http'))) return null;
  return link.origin;
}

class Api {
  Api(this.server, {this.token = '', http.Client? client}) : _client = client ?? http.Client();

  final String server;
  String token;
  final http.Client _client;

  /// The demo gives every visitor a copy of their own and names it in a cookie. It ends with the app and is not kept.
  String _copy = '';

  Map<String, String> get _headers => {if (token.isNotEmpty) 'Authorization': 'Bearer $token', if (_copy.isNotEmpty) 'Cookie': _copy};

  void _noteCopy(http.Response answer) => _copy = RegExp('site_khabar_visitor=[^;,]+').stringMatch(answer.headers['set-cookie'] ?? '') ?? _copy;

  /// Nobody signs in to the demo. Its page Today opens the copy for a manager.
  Future<void> openDemo() async {
    try {
      _noteCopy(await _client.get(Uri.parse('$server/today'), headers: _headers).timeout(const Duration(seconds: 40)));
    } catch (_) {
      throw NotReached();
    }
    if (_copy.isEmpty) throw NotReached();
  }

  Future<Map<String, dynamic>> get(String path) => _read(() => _client.get(Uri.parse('$server$path'), headers: _headers));

  Future<Map<String, dynamic>> delete(String path) => _read(() => _client.delete(Uri.parse('$server$path'), headers: _headers));

  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic> body = const {}]) =>
      _read(() => _client.post(Uri.parse('$server$path'), headers: {..._headers, 'Content-Type': 'application/json'}, body: jsonEncode(body)));

  Future<Map<String, dynamic>> turn(String call, Map<String, String> fields, Uint8List? sound) => _upload('/api/calls/$call/turns', fields, sound);

  /// What the manager said, as words to look at. Nothing is saved by it.
  Future<String> heard(Uint8List sound) async => (await _upload('/api/heard', const {}, sound))['words'] as String;

  Future<Map<String, dynamic>> _upload(String path, Map<String, String> fields, Uint8List? sound) => _read(() async {
    final request = http.MultipartRequest('POST', Uri.parse('$server$path'))
      ..headers.addAll(_headers)
      ..fields.addAll(fields);
    if (sound != null) {
      request.files.add(http.MultipartFile.fromBytes('audio', sound, filename: 'speech.m4a', contentType: MediaType('audio', 'mp4')));
    }
    return http.Response.fromStream(await _client.send(request));
  });

  Future<Map<String, dynamic>> _read(Future<http.Response> Function() ask) async {
    final http.Response answer;
    try {
      answer = await ask().timeout(const Duration(seconds: 40));
    } catch (_) {
      throw NotReached();
    }
    _noteCopy(answer);
    dynamic body;
    try {
      body = jsonDecode(utf8.decode(answer.bodyBytes));
    } on FormatException {
      body = null;
    }
    if (answer.statusCode == 200 && body is Map<String, dynamic>) return body;
    final reason = body is Map && body['detail'] is String ? body['detail'] as String : '';
    // A gateway in front of the server says that the server itself was not reached. It gives no reason of ours.
    if ((answer.statusCode >= 502 && reason.isEmpty) || answer.statusCode == 200) throw NotReached();
    throw Refused(answer.statusCode, reason.isEmpty ? 'The server did not answer as expected' : reason);
  }
}

/// What the manager sees in the list of added phones.
String get phoneName => defaultTargetPlatform == TargetPlatform.iOS ? 'iPhone' : 'Android';

/// The key of this phone, kept by the phone in its own safe place.
class Kept {
  static const _safe = FlutterSecureStorage();

  static Future<({Api api, bool manager})?> read() async {
    final server = await _safe.read(key: 'server'), token = await _safe.read(key: 'token');
    if (server == null || token == null) return null;
    return (api: Api(server, token: token), manager: await _safe.read(key: 'role') == 'manager');
  }

  static Future<void> write(Api api, {required bool manager}) async {
    await _safe.write(key: 'server', value: api.server);
    await _safe.write(key: 'token', value: api.token);
    await _safe.write(key: 'role', value: manager ? 'manager' : 'worker');
  }

  static Future<void> forget() => _safe.deleteAll();
}
