import 'dart:convert';
import 'dart:ui';

import 'package:flutter/services.dart';

/// The words of the worker side, in ten Indian languages and English. The server writes the file.
late final Map<String, dynamic> _all;
String language = 'en-IN';

Future<void> loadWords() async {
  _all = jsonDecode(await rootBundle.loadString('assets/words.json')) as Map<String, dynamic>;
  final phone = PlatformDispatcher.instance.locale.languageCode;
  language = _all.keys.firstWhere((code) => code.startsWith('$phone-'), orElse: () => 'hi-IN');
}

Iterable<String> get languages => _all.keys;

String ownName(String code) => _all[code]['own_name'] as String;

String t(String key) => _all[language][key] as String;

List<String> get months => List<String>.from(_all[language]['months'] as List);

/// A moment comes from the server in UTC, a plain day is the same everywhere.
String dayInWords(String day) {
  final clock = day.contains('T') || day.contains(' '), zone = RegExp(r'(Z|[+-]\d\d:?\d\d)$').hasMatch(day);
  final when = DateTime.parse(clock && !zone ? '${day}Z' : day).toLocal();
  return '${when.day} ${months[when.month - 1]}';
}

/// The server counts every sign of an Indian letter, so a field has to count them too.
TextInputFormatter atMost(int most) => TextInputFormatter.withFunction((old, now) {
  if (now.text.runes.length <= most) return now;
  if (old.text.runes.length == most) return old;
  final text = String.fromCharCodes(now.text.runes.take(most));
  return TextEditingValue(text: text, selection: TextSelection.collapsed(offset: text.length));
});

String rupees(int paise) {
  final whole = (paise.abs() ~/ 100).toString();
  if (whole.length <= 3) return '${paise < 0 ? '-' : ''}₹$whole';
  final last = whole.substring(whole.length - 3);
  final first = whole.substring(0, whole.length - 3).replaceAllMapped(RegExp(r'\B(?=(\d{2})+$)'), (_) => ',');
  return '${paise < 0 ? '-' : ''}₹$first,$last';
}
