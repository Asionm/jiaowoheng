import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';

class RecommendationDeck extends StatefulWidget {
  const RecommendationDeck({
    required this.items,
    required this.onOpen,
    required this.onFeedback,
    super.key,
  });
  final List<Recommendation> items;
  final ValueChanged<Recommendation> onOpen;
  final void Function(Recommendation, String) onFeedback;
  @override
  State<RecommendationDeck> createState() => _RecommendationDeckState();
}

class _RecommendationDeckState extends State<RecommendationDeck>
    with SingleTickerProviderStateMixin {
  final _pages = PageController();
  Timer? _wheelThrottle;
  late final _motion = AnimationController(
    vsync: this,
    duration: const Duration(seconds: 24),
  );
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.disableAnimationsOf(context)) {
      _motion.stop();
    } else {
      _motion.repeat();
    }
  }

  @override
  void dispose() {
    _wheelThrottle?.cancel();
    _pages.dispose();
    _motion.dispose();
    super.dispose();
  }

  void _handlePointerSignal(PointerSignalEvent event) {
    if (event is! PointerScrollEvent ||
        event.scrollDelta.dy.abs() <= event.scrollDelta.dx.abs()) {
      return;
    }
    GestureBinding.instance.pointerSignalResolver.register(
      event,
      _turnWithWheel,
    );
  }

  void _turnWithWheel(PointerSignalEvent event) {
    final scrollEvent = event as PointerScrollEvent;
    scrollEvent.respond(allowPlatformDefault: false);
    if (_wheelThrottle != null ||
        !_pages.hasClients ||
        !_pages.position.hasContentDimensions ||
        _pages.position.isScrollingNotifier.value) {
      return;
    }
    final direction = scrollEvent.scrollDelta.dy > 0 ? 1 : -1;
    final currentPage = (_pages.page ?? 0).round();
    final targetPage = (currentPage + direction)
        .clamp(0, widget.items.length - 1)
        .toInt();
    if (targetPage == currentPage) return;
    _wheelThrottle = Timer(const Duration(milliseconds: 320), () {
      _wheelThrottle = null;
    });
    if (MediaQuery.disableAnimationsOf(context)) {
      _pages.jumpToPage(targetPage);
    } else {
      unawaited(
        _pages.animateToPage(
          targetPage,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOutCubic,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: BorderRadius.circular(28),
    child: ColoredBox(
      color: const Color(0xff081e20),
      child: Stack(
        children: [
          Positioned.fill(
            child: RepaintBoundary(
              child: CustomPaint(painter: _Particles(_motion)),
            ),
          ),
          PageView.builder(
            controller: _pages,
            scrollDirection: Axis.vertical,
            itemCount: widget.items.length,
            itemBuilder: (context, index) => AnimatedBuilder(
              animation: _pages,
              builder: (context, _) {
                final page =
                    _pages.hasClients && _pages.position.hasContentDimensions
                    ? _pages.page ?? 0
                    : 0.0;
                final distance = (page - index).abs().clamp(0.0, 1.0);
                return Transform.scale(
                  scale: 1 - distance * .04,
                  child: Opacity(
                    opacity: 1 - distance * .45,
                    child: _RecommendationSlide(
                      item: widget.items[index],
                      onOpen: () => widget.onOpen(widget.items[index]),
                      onFeedback: (v) =>
                          widget.onFeedback(widget.items[index], v),
                    ),
                  ),
                );
              },
            ),
          ),
          if (widget.items.length > 1)
            Positioned(
              right: 8,
              top: 0,
              bottom: 0,
              child: IgnorePointer(
                child: Center(
                  child: AnimatedBuilder(
                    animation: _pages,
                    builder: (context, _) {
                      final current =
                          _pages.hasClients &&
                              _pages.position.hasContentDimensions
                          ? (_pages.page ?? 0).round()
                          : 0;
                      return Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          for (var i = 0; i < widget.items.length; i++)
                            AnimatedContainer(
                              duration: const Duration(milliseconds: 180),
                              margin: const EdgeInsets.symmetric(vertical: 3),
                              width: 3,
                              height: current == i ? 22 : 6,
                              decoration: BoxDecoration(
                                color: current == i
                                    ? const Color(0xff9ff7d5)
                                    : Colors.white24,
                                borderRadius: BorderRadius.circular(3),
                              ),
                            ),
                        ],
                      );
                    },
                  ),
                ),
              ),
            ),
          // Claim wheel signals before PageView, including during its animation.
          // Translucent hit testing keeps touch drags and buttons reachable.
          Positioned.fill(
            child: Listener(
              behavior: HitTestBehavior.translucent,
              onPointerSignal: _handlePointerSignal,
            ),
          ),
        ],
      ),
    ),
  );
}

class _RecommendationSlide extends StatelessWidget {
  const _RecommendationSlide({
    required this.item,
    required this.onOpen,
    required this.onFeedback,
  });
  final Recommendation item;
  final VoidCallback onOpen;
  final ValueChanged<String> onFeedback;
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final compact = constraints.maxHeight < 480;
      return Padding(
        padding: EdgeInsets.fromLTRB(24, compact ? 16 : 30, 28, 18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(
                  Icons.auto_awesome,
                  color: Color(0xff9ff7d5),
                  size: 18,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    item.source == 'community' ? '同好共性清单' : '基础清单',
                    style: const TextStyle(
                      color: Color(0xff9ff7d5),
                      fontSize: 13,
                      letterSpacing: 1,
                    ),
                  ),
                ),
                PopupMenuButton<String>(
                  tooltip: '推荐反馈',
                  iconColor: Colors.white70,
                  onSelected: onFeedback,
                  itemBuilder: (_) => const [
                    PopupMenuItem(value: 'helpful', child: Text('有帮助')),
                    PopupMenuItem(value: 'dismissed', child: Text('不感兴趣')),
                    PopupMenuItem(value: 'less', child: Text('减少此类')),
                  ],
                ),
              ],
            ),
            Expanded(
              child: SingleChildScrollView(
                physics: const NeverScrollableScrollPhysics(),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(height: compact ? 12 : 36),
                    Text(
                      item.title,
                      style: TextStyle(
                        color: const Color(0xffedfff7),
                        fontSize: compact ? 28 : 38,
                        height: 1.2,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -.6,
                      ),
                    ),
                    const SizedBox(height: 14),
                    Text(
                      item.goal,
                      style: const TextStyle(
                        color: Color(0xffbdd8cf),
                        fontSize: 15,
                        height: 1.6,
                      ),
                    ),
                    const SizedBox(height: 20),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        _detail('${item.tasks.length} 项任务'),
                        _detail('约 ${item.estimated_minutes} 分钟'),
                      ],
                    ),
                    if (!compact) ...[
                      const SizedBox(height: 28),
                      for (final task in item.tasks.take(3))
                        Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: Row(
                            children: [
                              Container(
                                width: 5,
                                height: 5,
                                decoration: const BoxDecoration(
                                  color: Color(0xff91cfbc),
                                  shape: BoxShape.circle,
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  task.title,
                                  style: const TextStyle(
                                    color: Color(0xffdbede6),
                                    fontSize: 14,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                    ],
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),
            Text(
              item.reason,
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                color: Color(0xffc3dbd2),
                height: 1.6,
                fontSize: 13,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              item.source == 'community'
                  ? '${item.contributor_count} 位授权贡献者${item.data_origin == 'simulated' ? ' · 演示数据' : ''}'
                  : '内置通用内容',
              style: const TextStyle(color: Color(0xff8db2a9), fontSize: 12),
            ),
            const SizedBox(height: 18),
            SizedBox(
              width: double.infinity,
              child: FilledButton(
                style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xffb5f9d8),
                  foregroundColor: const Color(0xff123a30),
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(16),
                  ),
                ),
                onPressed: onOpen,
                child: const Text(
                  '查看清单',
                  style: TextStyle(fontWeight: FontWeight.bold),
                ),
              ),
            ),
          ],
        ),
      );
    },
  );
  Widget _detail(String text) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
    decoration: BoxDecoration(
      color: const Color(0x1739cdb5),
      borderRadius: BorderRadius.circular(8),
      border: Border.all(color: const Color(0x3553e0bd)),
    ),
    child: Text(
      text,
      style: const TextStyle(color: Color(0xffc3f7df), fontSize: 12),
    ),
  );
}

class _Particles extends CustomPainter {
  _Particles(this.animation) : super(repaint: animation);
  final Animation<double> animation;
  static final _points = List.generate(52, (i) {
    final random = math.Random(i * 71 + 19);
    return (random.nextDouble(), random.nextDouble(), random.nextDouble());
  });
  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    canvas.drawRect(
      rect,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xff102e30), Color(0xff081b22), Color(0xff153f35)],
        ).createShader(rect),
    );
    final phase = animation.value * math.pi * 2;
    final glow = Offset(
      size.width * (.65 + .12 * math.sin(phase)),
      size.height * .35,
    );
    canvas.drawCircle(
      glow,
      size.width * .8,
      Paint()
        ..shader = RadialGradient(
          colors: const [Color(0x2839cdb5), Color(0x0039cdb5)],
        ).createShader(Rect.fromCircle(center: glow, radius: size.width * .8)),
    );
    final paint = Paint();
    for (final (x, y, depth) in _points) {
      final point = Offset(
        (x + math.sin(phase + y * 8) * .025) * size.width,
        ((y - animation.value * (depth > .65 ? 2 : 1)) % 1) * size.height,
      );
      paint.color = const Color(0xff9ff7d5)
          .withValues(alpha: .12 + depth * .35);
      canvas.drawCircle(point, .6 + depth * 1.4, paint);
      if (depth > .7) {
        paint.color = const Color(0xff65d8d0).withValues(alpha: .1);
        paint.strokeWidth = .6;
        canvas.drawLine(
          point,
          point + Offset(12 * math.sin(phase + x), 20),
          paint,
        );
      }
    }
  }

  @override
  bool shouldRepaint(covariant _Particles oldDelegate) =>
      oldDelegate.animation != animation;
}
