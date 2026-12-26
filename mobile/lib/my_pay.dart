import 'dart:math';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'look.dart';
import 'scene.dart';
import 'ticket.dart' show capital, hoursOf;
import 'whole.dart';
import 'words.dart';
import 'worker.dart' show leave;

/// The pay is the worker's own. If the site uses PINs, it stays closed until the PIN is right.
class PayScreen extends StatefulWidget {
  const PayScreen({super.key, required this.api});
  final Api api;

  @override
  State<PayScreen> createState() => _PayScreenState();
}

class _PayScreenState extends State<PayScreen> {
  final pin = TextEditingController();
  Map<String, dynamic>? pay;
  bool asksPin = false;
  String problem = '';

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    pin.dispose();
    super.dispose();
  }

  Future<void> load() async {
    final given = pin.text;
    pin.clear();
    try {
      final answer = await widget.api.post('/api/me/pay', {'pin': given});
      if (mounted) {
        setState(() {
          pay = answer;
          problem = '';
        });
      }
    } on NotReached {
      if (mounted) setState(() => problem = t('not_reached'));
    } on Refused catch (refused) {
      if (!mounted) return;
      if (refused.status == 401) return leave(context, t('switched_off'));
      setState(() {
        asksPin = refused.status == 403;
        problem = refused.status == 423
            ? t('pin_locked')
            : refused.status == 403
            ? (given.isEmpty ? '' : t('pin_wrong'))
            : t('not_reached');
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final known = pay;
    if (known != null && known['known'] == true) return _Month(known);
    return LayoutBuilder(
      builder: (context, room) => SingleChildScrollView(
        child: Stack(
          children: [
            Positioned.fill(child: SiteScene(part: DayPart.at(DateTime.now()), horizon: .8, worker: .42, workerAt: .5)),
            ConstrainedBox(
              constraints: BoxConstraints(minHeight: room.maxHeight, minWidth: double.infinity),
              child: SafeArea(
                child: Padding(
                  padding: EdgeInsets.fromLTRB(20, 12, 20, Dock.room(context)),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Whole(child: Text(t('my_pay'), style: heavy(40, Colors.white))),
                      const SizedBox(height: 14),
                      if (problem.isNotEmpty) Message(problem),
                      if (known != null)
                        Area(color: paper, child: Whole(child: Text(t('pay_unknown'), style: heavy(26, ink))))
                      else if (asksPin)
                        _pin()
                      else if (problem.isEmpty)
                        const Center(child: CircularProgressIndicator())
                      else
                        FilledButton.icon(onPressed: load, icon: const Icon(Icons.refresh_rounded, size: 30), label: Whole(child: Text(t('send_again')))),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _pin() => Area(
    color: navy,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Whole(child: Text(t('enter_pin'), style: heavy(28, Colors.white))),
        const SizedBox(height: 14),
        TextField(
          controller: pin,
          obscureText: true,
          maxLength: 4,
          textAlign: TextAlign.center,
          style: heavy(44, ink).copyWith(letterSpacing: 18),
          keyboardType: TextInputType.number,
          inputFormatters: [FilteringTextInputFormatter.digitsOnly],
          decoration: InputDecoration(semanticCounterText: t('enter_pin'), counterText: ''),
          onSubmitted: (_) => load(),
        ),
        const SizedBox(height: 14),
        FilledButton(onPressed: load, child: const Icon(Icons.lock_open, size: 34)),
      ],
    ),
  );
}

class _Month extends StatelessWidget {
  const _Month(this.pay);
  final Map<String, dynamic> pay;

  @override
  Widget build(BuildContext context) {
    final first = DateTime.parse(pay['month'] as String), days = [for (final one in pay['days'] as List? ?? []) one as Map<String, dynamic>];
    final advances = pay['advances'] as List? ?? [], overtime = days.fold(0, (sum, one) => sum + (one['overtime_minutes'] as int));
    final worked = days.fold(0, (sum, one) => sum + (one['half_days'] as int));
    return ListView(
      padding: EdgeInsets.only(bottom: Dock.room(context) + 26),
      children: [
        SceneHead(
          title: t('my_pay'),
          under: months[first.month - 1],
          height: 350,
          rise: .3,
          child: Padding(
            padding: const EdgeInsets.only(top: 14, right: 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(rupees(pay['earned_paise'] as int), style: heavy(72, const Color(0xFFFFD27A)).copyWith(height: 1.05)),
                ),
                Whole(child: Text(t('earned'), style: heavy(22, Colors.white))),
              ],
            ),
          ),
        ),
        Transform.translate(
          offset: const Offset(0, -34),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Area(
                  color: amber,
                  child: Wrap(
                    spacing: 30,
                    runSpacing: 12,
                    alignment: WrapAlignment.spaceBetween,
                    children: [
                      _figure(t('to_pay'), rupees(pay['balance_paise'] as int), 40),
                      if (pay['pay_day'] != null) _figure(t('next_pay_day'), dayInWords(pay['pay_day'] as String), 30),
                    ],
                  ),
                ),
                if (days.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  _Days(first, DateTime.parse(pay['today'] as String), days, pay['leave'] as List, worked),
                ],
                if (overtime > 0) ...[const SizedBox(height: 10), _Overtime(days, overtime)],
                if (advances.isNotEmpty) ...[const SizedBox(height: 10), _Advances(advances)],
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _figure(String label, String value, double size) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Whole(child: Text(label, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: ink))),
      FittedBox(fit: BoxFit.scaleDown, child: Text(value, style: heavy(size, ink))),
    ],
  );
}

class _Total extends StatelessWidget {
  const _Total(this.number, this.label, this.icon);
  final String number, label;
  final IconData icon;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Expanded(
        child: Wrap(
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 14,
          children: [
            Whole(child: Text(number, style: heavy(54, ink))),
            Whole(child: Text(label, style: heavy(23, ink))),
          ],
        ),
      ),
      Icon(icon, size: 44, color: ink),
    ],
  );
}

enum _Kind { full, half, leave, none, later }

class _Days extends StatelessWidget {
  const _Days(this.first, this.today, this.days, this.away, this.worked);
  final DateTime first, today;
  final List<Map<String, dynamic>> days;
  final List<dynamic> away;
  final int worked;

  _Kind kind(DateTime day) {
    final came = days.where((one) => DateTime.parse(one['day'] as String).day == day.day).firstOrNull;
    if (came != null && (came['half_days'] as int) > 0) return came['half_days'] == 2 ? _Kind.full : _Kind.half;
    for (final one in away) {
      if (!day.isBefore(DateTime.parse(one['from'] as String)) && !day.isAfter(DateTime.parse(one['to'] as String))) return _Kind.leave;
    }
    return day.isAfter(today) ? _Kind.later : _Kind.none;
  }

  @override
  Widget build(BuildContext context) {
    final last = DateTime(first.year, first.month + 1, 0).day;
    return Area(
      color: paper,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Total('${worked ~/ 2}${worked.isOdd ? '½' : ''}', t('worked'), Icons.event_available_rounded),
          const SizedBox(height: 10),
          LayoutBuilder(
            builder: (context, room) {
              final size = min(46.0, (room.maxWidth - 6 * 6) / 7), gap = (room.maxWidth - size * 7) / 6 - .01;
              return Wrap(
                spacing: gap,
                runSpacing: 7,
                children: [for (var day = 1; day <= last; day++) _dot(size, kind(DateTime(first.year, first.month, day)), '$day', isToday: day == today.day)],
              );
            },
          ),
          const SizedBox(height: 14),
          Wrap(
            spacing: 18,
            runSpacing: 8,
            children: [
              for (final (kind, label) in [(_Kind.full, t('full')), (_Kind.half, t('half')), (_Kind.leave, t('leave'))])
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    _dot(24, kind, ''),
                    const SizedBox(width: 8),
                    Flexible(child: Whole(child: Text(capital(label), style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: ink)))),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _dot(double size, _Kind kind, String number, {bool isToday = false}) => Container(
    width: size,
    height: size,
    alignment: Alignment.center,
    decoration: BoxDecoration(
      shape: BoxShape.circle,
      border: isToday ? Border.all(color: ink, width: 3.5) : null,
      color: switch (kind) {
        _Kind.full => amber,
        _Kind.leave => sky,
        _Kind.half => null,
        _Kind.none => const Color(0xFFE9DDBF),
        _Kind.later => const Color(0x00000000),
      },
      gradient: kind == _Kind.half ? const LinearGradient(begin: Alignment.bottomCenter, end: Alignment.topCenter, colors: [amber, amber, Color(0xFFFFE3A6), Color(0xFFFFE3A6)], stops: [0, .5, .5, 1]) : null,
    ),
    child: number.isEmpty
        ? null
        : Padding(
            padding: const EdgeInsets.all(8),
            child: FittedBox(
              child: Text(number, style: heavy(18, kind == _Kind.later || kind == _Kind.none ? onPaper : ink)),
            ),
          ),
  );
}

/// One bar for each day with more hours, as tall as they were many.
class _Overtime extends StatelessWidget {
  const _Overtime(this.days, this.all);
  final List<Map<String, dynamic>> days;
  final int all;

  @override
  Widget build(BuildContext context) {
    final late = [for (final one in days) if (one['overtime_minutes'] as int > 0) one];
    final shown = late.length > 9 ? late.sublist(late.length - 9) : late, most = shown.map((one) => one['overtime_minutes'] as int).reduce(max);
    return Area(
      color: const Color(0xFFC9B8E8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Total(hoursOf(all), t('overtime'), Icons.more_time_rounded),
          const SizedBox(height: 10),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              for (final one in shown)
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 3),
                    child: Column(
                      children: [
                        FittedBox(fit: BoxFit.scaleDown, child: Text(hoursOf(one['overtime_minutes'] as int), style: heavy(18, ink))),
                        Container(
                          height: 12 + 62 * (one['overtime_minutes'] as int) / most,
                          constraints: const BoxConstraints(maxWidth: 40),
                          decoration: BoxDecoration(color: dusk, borderRadius: BorderRadius.circular(10)),
                        ),
                        const SizedBox(height: 4),
                        FittedBox(fit: BoxFit.scaleDown, child: Text('${DateTime.parse(one['day'] as String).day}', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: ink))),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Advances extends StatelessWidget {
  const _Advances(this.advances);
  final List<dynamic> advances;

  @override
  Widget build(BuildContext context) => Area(
    color: sunset,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Whole(child: Text(t('advances'), style: heavy(23, ink))),
        for (final one in advances)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 16,
              children: [
                Whole(child: Text(dayInWords(one['day'] as String), style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: ink))),
                Whole(child: Text(rupees(one['amount_paise'] as int), style: heavy(38, ink))),
              ],
            ),
          ),
      ],
    ),
  );
}
