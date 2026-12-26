import 'dart:math';

import 'package:flutter/rendering.dart';
import 'package:material_ui/material_ui.dart';

/// Keeps every word in one piece. If the longest word is wider than the room, the whole text gets a little smaller.
class Whole extends SingleChildRenderObjectWidget {
  const Whole({super.key, required Widget super.child});

  @override
  RenderObject createRenderObject(BuildContext context) => _RenderWhole();
}

class _RenderWhole extends RenderProxyBox {
  double part = 1;

  /// How wide the text has to be, and how much smaller it is then drawn.
  (double, double) _room(double most) {
    final longest = child!.getMinIntrinsicWidth(double.infinity).ceilToDouble();
    return longest > most && most > 0 ? (longest, most / longest) : (most, 1);
  }

  @override
  double computeMinIntrinsicWidth(double height) => 0;

  double _tall(double width) {
    final (wide, smaller) = _room(width);
    return child!.getMaxIntrinsicHeight(wide) * smaller;
  }

  @override
  double computeMinIntrinsicHeight(double width) => _tall(width);

  @override
  double computeMaxIntrinsicHeight(double width) => _tall(width);

  (BoxConstraints, double) _inside(BoxConstraints limits) {
    final (wide, smaller) = _room(limits.maxWidth);
    return (BoxConstraints(minWidth: min(limits.minWidth / smaller, wide), maxWidth: wide), smaller);
  }

  @override
  Size computeDryLayout(BoxConstraints constraints) {
    final (inside, smaller) = _inside(constraints);
    return constraints.constrain(child!.getDryLayout(inside) * smaller);
  }

  @override
  double? computeDryBaseline(BoxConstraints constraints, TextBaseline baseline) {
    final (inside, smaller) = _inside(constraints);
    final line = child!.getDryBaseline(inside, baseline);
    return line == null ? null : line * smaller;
  }

  @override
  double? computeDistanceToActualBaseline(TextBaseline baseline) {
    final line = child!.getDistanceToActualBaseline(baseline);
    return line == null ? null : line * part;
  }

  @override
  void performLayout() {
    final (inside, smaller) = _inside(constraints);
    part = smaller;
    child!.layout(inside, parentUsesSize: true);
    size = constraints.constrain(child!.size * part);
  }

  @override
  void applyPaintTransform(RenderBox child, Matrix4 transform) => transform.scaleByDouble(part, part, 1, 1);

  @override
  bool hitTestChildren(BoxHitTestResult result, {required Offset position}) => result.addWithPaintTransform(
    transform: Matrix4.diagonal3Values(part, part, 1),
    position: position,
    hitTest: (result, inside) => child!.hitTest(result, position: inside),
  );

  @override
  void paint(PaintingContext context, Offset offset) {
    if (part == 1) return super.paint(context, offset);
    layer = context.pushTransform(needsCompositing, offset, Matrix4.diagonal3Values(part, part, 1), super.paint, oldLayer: layer as TransformLayer?);
  }
}
