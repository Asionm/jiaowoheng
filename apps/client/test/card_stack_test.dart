import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/rendering.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/shared/ui/card_stack.dart';
import 'package:jiawoheng_client/shared/ui/components.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';

class _WorkCounts {
  int builds = 0, layouts = 0, paints = 0;
}

class _PaintProbe extends SingleChildRenderObjectWidget {
  const _PaintProbe(this.counts, {required super.child});
  final _WorkCounts counts;
  @override
  RenderObject createRenderObject(BuildContext context) => _ProbeBox(counts);
}

class _ProbeBox extends RenderProxyBox {
  _ProbeBox(this.counts);
  final _WorkCounts counts;
  @override
  void performLayout() {
    counts.layouts++;
    super.performLayout();
  }

  @override
  void paint(PaintingContext context, Offset offset) {
    counts.paints++;
    super.paint(context, offset);
  }
}

ImageFilterLayer? _cardFilter(WidgetTester tester, Finder finder) {
  var object = tester.renderObject(finder);
  while (object.debugLayer == null) {
    object = object.parent!;
  }
  Layer? layer = object.debugLayer;
  while (layer != null) {
    if (layer is ImageFilterLayer) return layer;
    layer = layer.parent;
  }
  return null;
}

void main() {
  testWidgets(
    'long drag follows every pointer delta without rebuilding or laying out card content',
    (tester) async {
      final front = _WorkCounts(), rear = _WorkCounts();
      Widget card(String id, _WorkCounts counts) {
        counts.builds++;
        return _PaintProbe(
          counts,
          child: Surface(child: SizedBox(height: 180, child: Text(id))),
        );
      }

      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: Scaffold(
            body: ListView(
              children: [
                AppCardStack(
                  cards: [
                    CardStackEntry('one', (_) => card('Front content', front)),
                    CardStackEntry(
                      'two',
                      (_) => card('Actual rear content', rear),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        rear.paints,
        greaterThan(0),
        reason: 'The real rear subtree must be painted from the start.',
      );
      expect(find.text('左右滑动，看看另一张'), findsNothing);
      expect(_cardFilter(tester, find.text('Front content')), isNull);
      final rearFilter = _cardFilter(tester, find.text('Actual rear content'));
      expect(rearFilter, isNotNull, reason: 'Only the rear card is blurred.');
      final gaussian = rearFilter!.imageFilter;
      final work = [
        front.builds,
        front.layouts,
        front.paints,
        rear.builds,
        rear.layouts,
        rear.paints,
      ];
      final marker = find.byKey(const ValueKey('card-stack-front-one'));
      final drag = await tester.startGesture(
        tester.getCenter(find.text('Front content')),
      );
      await drag.moveBy(const Offset(28, 0));
      await tester.pump();
      var before = tester.getCenter(marker).dx;
      for (final dx in [80.0, 130.0, -70.0, 110.0]) {
        await drag.moveBy(Offset(dx, 0));
        await tester.pump(const Duration(milliseconds: 16));
        final after = tester.getCenter(marker).dx;
        expect(
          after - before,
          closeTo(dx, .001),
          reason: 'The card must keep following beyond the old 60px cap.',
        );
        before = after;
        expect(
          _cardFilter(tester, find.text('Actual rear content')),
          same(rearFilter),
        );
        expect(rearFilter.imageFilter, same(gaussian));
      }
      expect(
        [
          front.builds,
          front.layouts,
          front.paints,
          rear.builds,
          rear.layouts,
          rear.paints,
        ],
        work,
        reason: 'Pointer ticks may only transform cached layers.',
      );
      await drag.up();
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('card-stack-front-two')),
        findsOneWidget,
      );
      expect(_cardFilter(tester, find.text('Actual rear content')), isNull);
      expect(_cardFilter(tester, find.text('Front content')), isNotNull);
    },
  );

  testWidgets(
    'exposed rear controls are real but cannot receive taps or accessibility focus',
    (tester) async {
      final semantics = tester.ensureSemantics();
      var tapped = 0;
      try {
        await tester.pumpWidget(
          MaterialApp(
            theme: appTheme(),
            home: Scaffold(
              body: ListView(
                children: [
                  AppCardStack(
                    cards: [
                      CardStackEntry(
                        'one',
                        (_) => const Surface(
                          child: SizedBox(height: 180, child: Text('Front')),
                        ),
                      ),
                      CardStackEntry(
                        'two',
                        (_) => Surface(
                          child: Column(
                            children: [
                              TextButton(
                                onPressed: () => tapped++,
                                child: const Text('Rear action'),
                              ),
                              const SizedBox(height: 160),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Rear action'), findsOneWidget);
        expect(find.bySemanticsLabel('Rear action'), findsNothing);
        await tester.tap(find.text('Rear action'), warnIfMissed: false);
        await tester.pumpAndSettle();
        expect(tapped, 0);
        await tester.tap(find.byTooltip('下一张卡片'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Rear action'));
        await tester.pumpAndSettle();
        expect(tapped, 1);
      } finally {
        semantics.dispose();
      }
    },
  );

  testWidgets(
    'generic cards accept any module without category controls and retain selection on insert',
    (tester) async {
      Widget page(List<String> ids) => MaterialApp(
        theme: appTheme(),
        home: Scaffold(
          body: ListView(
            children: [
              AppCardStack(
                cards: [
                  for (final id in ids)
                    CardStackEntry(
                      id,
                      (_) => Surface(child: Text('Content $id')),
                    ),
                ],
              ),
            ],
          ),
        ),
      );
      await tester.pumpWidget(page(['first', 'arbitrary-module']));
      await tester.pumpAndSettle();
      expect(find.byType(ChoiceChip), findsNothing);
      await tester.tap(find.byTooltip('下一张卡片'));
      await tester.pumpAndSettle();
      expect(find.text('Content arbitrary-module'), findsOneWidget);
      await tester.pumpWidget(
        page(['new-source', 'first', 'arbitrary-module']),
      );
      await tester.pumpAndSettle();
      expect(find.text('Content arbitrary-module'), findsOneWidget);
      expect(find.text('3 / 3'), findsOneWidget);
      await tester.pumpWidget(page(['arbitrary-module']));
      await tester.pumpAndSettle();
      expect(find.text('Content arbitrary-module'), findsOneWidget);
      expect(find.byTooltip('下一张卡片'), findsNothing);
    },
  );

  testWidgets(
    'drag lifts the physical card and a short release returns it without changing content',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: Scaffold(
            body: ListView(
              children: [
                AppCardStack(
                  cards: [
                    CardStackEntry(
                      'one',
                      (_) => const Surface(
                        child: SizedBox(height: 180, child: Text('First card')),
                      ),
                    ),
                    CardStackEntry(
                      'two',
                      (_) => const Surface(
                        child: SizedBox(
                          height: 180,
                          child: Text('Second card'),
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      );
      final center = tester.getCenter(find.text('First card'));
      final drag = await tester.startGesture(center);
      await drag.moveBy(const Offset(26, 0));
      await drag.moveBy(const Offset(16, 0));
      await tester.pump();
      final card = find.byKey(const ValueKey('card-stack-front-one'));
      expect(tester.getTopLeft(card).dx, greaterThan(12));
      await tester.pump(const Duration(milliseconds: 400));
      await drag.up();
      await tester.pumpAndSettle();
      expect(find.text('First card'), findsOneWidget);
      expect(find.text('1 / 2'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );
}
