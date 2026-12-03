part of 'card_stack.dart';

class _DeckSwap {
  const _DeckSwap(this.from, this.to, this.direction, this.startDrag);
  final int from, to, direction;
  final double startDrag;
}

class _CardPose {
  const _CardPose(
    this.x,
    this.y,
    this.scale,
    this.angle,
    this.order,
    this.visible, {
    this.blur = 0,
  });
  final double x, y, scale, angle, order, blur;
  final bool visible;
  Matrix4 matrix(double width, double top) => Matrix4.identity()
    ..translateByDouble(width / 2 + x, top + y, 0, 1)
    ..rotateZ(angle)
    ..scaleByDouble(scale, scale, 1, 1)
    ..translateByDouble(-width / 2, 0, 0, 1);
}

/// Paint-only input. Pointer updates never call setState, build, or layout.
class _DeckMotion extends ChangeNotifier {
  int selected = 0, count = 0, direction = 1;
  double drag = 0, progress = 0;
  _DeckSwap? swap;
  double get currentDrag => swap?.from == swap?.to && swap != null
      ? swap!.startDrag * (1 - Curves.easeOutCubic.transform(progress))
      : drag;
  void configure(int index, int length) {
    selected = index;
    count = length;
  }

  void beginDrag(double dx) {
    swap = null;
    progress = 0;
    setDrag(dx);
  }

  void setDrag(double dx) {
    drag = dx;
    if (dx != 0) direction = dx < 0 ? 1 : -1;
    notifyListeners();
  }

  void beginSwap(int from, int to, int step) {
    direction = step;
    swap = _DeckSwap(from, to, step, drag);
    progress = 0;
    notifyListeners();
  }

  void setProgress(double value) {
    progress = value;
    notifyListeners();
  }

  void reset() {
    swap = null;
    progress = 0;
    drag = 0;
    notifyListeners();
  }

  static double _backY(double depth) =>
      depth <= 1 ? -52 * depth : -52 - 48 * (depth - 1).clamp(0, 1);
  static double _scale(double depth) => 1 - .055 * depth.clamp(0, 2);
  static double _angle(double depth) =>
      depth <= 1 ? -.018 * depth : -.018 + .034 * (depth - 1).clamp(0, 1);
  static double _mix(double a, double b, double t) => a + (b - a) * t;
  static double _blur(double depth) => 4 * depth.clamp(0, 1.5);

  _CardPose pose(int index, double width) {
    final change = swap;
    final from = change?.from ?? selected;
    final rank = ((index - from) * direction) % count;
    final dx = change?.startDrag ?? drag;
    final lift = (dx.abs() / width).clamp(0.0, .8) * .6;
    final paging = change != null && change.from != change.to;
    if (!paging) {
      final returnT = change == null
          ? 0.0
          : Curves.easeOutCubic.transform(progress);
      if (rank == 0) {
        final x = dx * (1 - returnT);
        return _CardPose(
          x,
          -math.min(x.abs() * .04, 12.0),
          1,
          (x / width * .08).clamp(-.12, .12),
          0,
          true,
        );
      }
      final depth = rank - lift * (1 - returnT);
      return _CardPose(
        0,
        _backY(depth),
        _scale(depth),
        _angle(depth),
        depth,
        rank <= 3,
        blur: _blur(rank.toDouble()),
      );
    }
    final t = Curves.easeInOutCubic.transform(progress);
    if (rank == 0) {
      final fling = -direction * (width + 24);
      final firstHalf = progress < .5;
      final pathT = Curves.easeOutCubic.transform(
        firstHalf ? progress * 2 : (progress - .5) * 2,
      );
      final x = firstHalf ? _mix(dx, fling, pathT) : _mix(fling, 0, pathT);
      final endDepth = (count - 1).toDouble();
      return _CardPose(
        x,
        _mix(-math.min(dx.abs() * .04, 12.0), _backY(endDepth), t),
        _mix(1, _scale(endDepth), t),
        _mix((dx / width * .08).clamp(-.12, .12), _angle(endDepth), t),
        firstHalf ? -1 : endDepth,
        firstHalf || endDepth <= 2,
        blur: firstHalf ? 0 : _blur(endDepth),
      );
    }
    final depth = _mix(rank - lift, (rank - 1).toDouble(), t);
    return _CardPose(
      0,
      _backY(depth),
      _scale(depth),
      _angle(depth),
      depth,
      rank <= 3,
      blur: _mix(_blur(rank.toDouble()), _blur((rank - 1).toDouble()), t),
    );
  }
}

class _CardDeck extends MultiChildRenderObjectWidget {
  const _CardDeck({required this.motion, required super.children});
  final _DeckMotion motion;
  @override
  _RenderCardDeck createRenderObject(BuildContext context) =>
      _RenderCardDeck(motion);
  @override
  void updateRenderObject(BuildContext context, _RenderCardDeck renderObject) =>
      renderObject.motion = motion;
}

class _DeckParentData extends ContainerBoxParentData<RenderBox> {
  final transform = LayerHandle<TransformLayer>();
  final filter = LayerHandle<ImageFilterLayer>();
  double blurSigma = -1;
}

/// Equal natural card extents are calculated once on layout. Animation only
/// updates transforms of cached, real child layers; there are no fake backs.
class _RenderCardDeck extends RenderBox
    with
        ContainerRenderObjectMixin<RenderBox, _DeckParentData>,
        RenderBoxContainerDefaultsMixin<RenderBox, _DeckParentData> {
  _RenderCardDeck(this._motion);
  _DeckMotion _motion;
  final _clip = LayerHandle<ClipRectLayer>();
  double get _top => childCount > 2
      ? 100
      : childCount > 1
      ? 52
      : 0;
  set motion(_DeckMotion value) {
    if (value != _motion) {
      if (attached) _motion.removeListener(_tick);
      _motion = value;
      if (attached) _motion.addListener(_tick);
    }
    markNeedsPaint();
    markNeedsSemanticsUpdate();
  }

  void _tick() => markNeedsPaint();
  @override
  void attach(PipelineOwner owner) {
    super.attach(owner);
    _motion.addListener(_tick);
  }

  @override
  void detach() {
    _motion.removeListener(_tick);
    super.detach();
  }

  @override
  void setupParentData(RenderBox child) {
    if (child.parentData is! _DeckParentData) {
      child.parentData = _DeckParentData();
    }
  }

  @override
  void dropChild(RenderObject child) {
    final data = child.parentData as _DeckParentData;
    data.transform.layer = null;
    data.filter.layer = null;
    super.dropChild(child);
  }

  @override
  void dispose() {
    _clip.layer = null;
    var child = firstChild;
    while (child != null) {
      final data = child.parentData as _DeckParentData;
      data.transform.layer = null;
      data.filter.layer = null;
      child = childAfter(child);
    }
    super.dispose();
  }

  @override
  void performLayout() {
    final width = constraints.maxWidth;
    var height = 0.0;
    var child = firstChild;
    while (child != null) {
      child.layout(BoxConstraints.tightFor(width: width), parentUsesSize: true);
      height = math.max(height, child.size.height);
      child = childAfter(child);
    }
    child = firstChild;
    while (child != null) {
      // Keep height open so a text-scale or data update still invalidates this
      // deck's natural extent instead of overflowing an old tight height.
      child.layout(
        BoxConstraints(minWidth: width, maxWidth: width, minHeight: height),
        parentUsesSize: true,
      );
      child = childAfter(child);
    }
    size = constraints.constrain(Size(width, height + _top));
  }

  @override
  Size computeDryLayout(BoxConstraints constraints) {
    var height = 0.0;
    var child = firstChild;
    while (child != null) {
      height = math.max(
        height,
        child
            .getDryLayout(BoxConstraints.tightFor(width: constraints.maxWidth))
            .height,
      );
      child = childAfter(child);
    }
    return constraints.constrain(Size(constraints.maxWidth, height + _top));
  }

  @override
  void paint(PaintingContext context, Offset offset) {
    final layers = <({RenderBox child, _CardPose pose})>[];
    var child = firstChild;
    var index = 0;
    while (child != null) {
      final pose = _motion.pose(index++, size.width);
      if (pose.visible) layers.add((child: child, pose: pose));
      child = childAfter(child);
    }
    layers.sort((a, b) => b.pose.order.compareTo(a.pose.order));
    _clip.layer = context.pushClipRect(
      needsCompositing,
      offset,
      (Offset.zero & size).inflate(14),
      (context, offset) {
        for (final layer in layers) {
          final data = layer.child.parentData! as _DeckParentData;
          data.transform.layer = context.pushTransform(
            needsCompositing,
            offset,
            layer.pose.matrix(size.width, _top),
            (context, offset) =>
                _paintCard(context, offset, layer.child, data, layer.pose.blur),
            oldLayer: data.transform.layer,
          );
        }
      },
      oldLayer: _clip.layer,
    );
  }

  void _paintCard(
    PaintingContext context,
    Offset offset,
    RenderBox child,
    _DeckParentData data,
    double sigma,
  ) {
    if (sigma <= .01) {
      context.paintChild(child, offset);
      return;
    }
    final filter = data.filter.layer ??= ImageFilterLayer();
    if (data.blurSigma != sigma) {
      filter.imageFilter = ui.ImageFilter.blur(
        sigmaX: sigma,
        sigmaY: sigma,
        tileMode: ui.TileMode.decal,
      );
      data.blurSigma = sigma;
    }
    // Blur only the cached rear card, never the page behind the deck. Holding a
    // drag reuses the same filter; it clears gradually when this card comes front.
    context.pushLayer(
      filter,
      (context, offset) => context.paintChild(child, offset),
      offset,
    );
  }

  @override
  bool hitTestChildren(BoxHitTestResult result, {required Offset position}) {
    var child = firstChild;
    var index = 0;
    while (child != null) {
      final current = child;
      if (index == _motion.selected) {
        return result.addWithPaintTransform(
          transform: _motion.pose(index, size.width).matrix(size.width, _top),
          position: position,
          hitTest: (result, position) =>
              current.hitTest(result, position: position),
        );
      }
      index++;
      child = childAfter(child);
    }
    return false;
  }

  @override
  void applyPaintTransform(RenderBox child, Matrix4 transform) {
    var current = firstChild;
    var index = 0;
    while (current != null && current != child) {
      current = childAfter(current);
      index++;
    }
    if (current != null) {
      transform.multiply(
        _motion.pose(index, size.width).matrix(size.width, _top),
      );
    }
  }
}
