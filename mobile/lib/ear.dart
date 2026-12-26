import 'dart:async';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

/// Sarvam hears up to 30 seconds at a time.
const longest = Duration(seconds: 28);

/// The loudest moment of a recording, in decibels below full, has to reach this. Even a soft voice does.
const softest = -45.0;

bool wasHeard(double loudest) => loudest >= softest;

/// Records one thing that is said, and knows how loud it is.
class Ear {
  final loudness = ValueNotifier(0.0);
  AudioRecorder? _recorder;
  Timer? _limit;
  StreamSubscription<Amplitude>? _meter;
  double _loudest = double.negativeInfinity;

  /// False if the microphone is not allowed.
  Future<bool> start(VoidCallback atTheLimit) async {
    final recorder = _recorder ??= AudioRecorder();
    if (!await recorder.hasPermission()) return false;
    final folder = await getTemporaryDirectory();
    await recorder.start(const RecordConfig(sampleRate: 16000, numChannels: 1, bitRate: 48000), path: '${folder.path}/speech.m4a');
    _loudest = double.negativeInfinity;
    _meter = recorder.onAmplitudeChanged(const Duration(milliseconds: 60)).listen((now) {
      _loudest = max(_loudest, now.current);
      loudness.value = ((now.current + 50) / 45).clamp(0, 1);
    });
    _limit = Timer(longest, atTheLimit);
    return true;
  }

  /// Nothing if nobody spoke. From silence the listening model can make up a word, also a yes.
  Future<Uint8List?> stop() async {
    _limit?.cancel();
    await _meter?.cancel();
    final path = await _recorder?.stop();
    if (path == null) return null;
    final file = File(path), sound = await file.readAsBytes();
    await file.delete();
    return wasHeard(_loudest) ? sound : null;
  }

  void dispose() {
    _limit?.cancel();
    _meter?.cancel();
    _recorder?.dispose();
    loudness.dispose();
  }
}
