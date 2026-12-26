import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import 'look.dart';

enum MicState { ready, listening, talking, waiting }

/// The button that is alive. It breathes while it waits, shows the real loudness while somebody speaks, and moves in slow
/// waves while the agent speaks.
class LivingMic extends StatefulWidget {
  const LivingMic({super.key, required this.state, required this.loudness, required this.label, required this.onTap, this.size = 128});
  final MicState state;

  /// From 0 for silence to 1 for a shout.
  final ValueListenable<double> loudness;
  final String label;
  final VoidCallback? onTap;
  final double size;

  @override
  State<LivingMic> createState() => _LivingMicState();
}

class _LivingMicState extends State<LivingMic> with SingleTickerProviderStateMixin {
  late final clock = AnimationController(vsync: this, duration: const Duration(seconds: 12));
  final heard = List.filled(48, 0.0, growable: true);

  @override
  void initState() {
    super.initState();
    widget.loudness.addListener(hear);
  }

  @override
  void didUpdateWidget(LivingMic old) {
    super.didUpdateWidget(old);
    if (old.loudness != widget.loudness) {
      old.loudness.removeListener(hear);
      widget.loudness.addListener(hear);
    }
    if (old.state != widget.state) heard.fillRange(0, heard.length, 0);
  }

  void hear() {
    heard
      ..removeLast()
      ..insert(0, widget.loudness.value);
    // Without movement the bars still show that the voice arrives.
    if (calm(context) && mounted) setState(() {});
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    calm(context) ? clock.stop() : clock.repeat();
  }

  @override
  void dispose() {
    widget.loudness.removeListener(hear);
    clock.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final (color, icon) = switch (widget.state) {
      MicState.listening => (sunset, Icons.stop_rounded),
      MicState.talking => (cream, Icons.mic_rounded),
      _ => (amber, Icons.mic_rounded),
    };
    return Semantics(
      button: true,
      label: widget.label,
      excludeSemantics: true,
      onTap: widget.onTap,
      child: GestureDetector(
        onTap: widget.onTap,
        behavior: HitTestBehavior.opaque,
        child: AnimatedBuilder(
          animation: clock,
          builder: (_, child) => CustomPaint(
            painter: _Waves(widget.state, clock.value, List.of(heard), widget.size / 2),
            child: Transform.scale(
              scale: widget.state == MicState.ready ? 1 + sin(clock.value * 2 * pi * 4) * .025 : 1 + (widget.state == MicState.listening ? heard.first * .06 : 0),
              child: child,
            ),
          ),
          child: AnimatedContainer(
            duration: Duration(milliseconds: calm(context) ? 0 : 320),
            curve: Curves.easeOutCubic,
            width: widget.size,
            height: widget.size,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color,
              border: Border.all(color: Color.lerp(color, Colors.white, .35)!, width: widget.size * .045),
              boxShadow: const [BoxShadow(color: Color(0x80000000), blurRadius: 24, offset: Offset(0, 10))],
            ),
            child: Icon(icon, size: widget.size * .52, color: ink),
          ),
        ),
      ),
    );
  }
}

class _Waves extends CustomPainter {
  _Waves(this.state, this.time, this.heard, this.radius);
  final MicState state;
  final double time, radius;
  final List<double> heard;

  @override
  void paint(Canvas canvas, Size size) {
    final middle = size.center(Offset.zero);
    switch (state) {
      case MicState.ready:
        for (var ring = 0; ring < 3; ring++) {
          final far = (time * 4 + ring / 3) % 1;
          canvas.drawCircle(middle, radius * (1 + far * .62), Paint()..color = amber.withValues(alpha: .34 * (1 - far)));
        }
      case MicState.listening:
        // The newest sound is on top and runs down both sides.
        for (var i = 0; i < heard.length; i++) {
          for (final side in const [-1, 1]) {
            final angle = -pi / 2 + side * pi * i / (heard.length - 1), way = Offset(cos(angle), sin(angle));
            final long = radius * (.05 + heard[i] * .62 * (1 - i / heard.length * .45));
            canvas.drawLine(
              middle + way * (radius * 1.12),
              middle + way * (radius * 1.12 + long),
              Paint()
                ..color = Color.lerp(cream, sunset, i / heard.length)!
                ..strokeWidth = radius * .065
                ..strokeCap = StrokeCap.round,
            );
          }
        }
      case MicState.talking:
        for (var ring = 0; ring < 3; ring++) {
          final path = Path();
          for (var step = 0; step <= 90; step++) {
            final angle = step / 90 * 2 * pi, wave = sin(angle * (5 + ring) + time * 2 * pi * (6 - ring * 2)) * .055 + sin(time * 2 * pi * 9 + ring) * .02;
            final point = middle + Offset(cos(angle), sin(angle)) * radius * (1.16 + ring * .17 + wave);
            step == 0 ? path.moveTo(point.dx, point.dy) : path.lineTo(point.dx, point.dy);
          }
          canvas.drawPath(
            path..close(),
            Paint()
              ..color = cream.withValues(alpha: .85 - ring * .27)
              ..style = PaintingStyle.stroke
              ..strokeWidth = radius * .05,
          );
        }
      case MicState.waiting:
        final around = Rect.fromCircle(center: middle, radius: radius * 1.18);
        final pen = Paint()
          ..color = cream
          ..style = PaintingStyle.stroke
          ..strokeCap = StrokeCap.round
          ..strokeWidth = radius * .1;
        for (var part = 0; part < 3; part++) {
          canvas.drawArc(around, time * 2 * pi * 10 + part * 2 * pi / 3, 1.1, false, pen);
        }
    }
  }

  @override
  bool shouldRepaint(_Waves old) => true;
}
