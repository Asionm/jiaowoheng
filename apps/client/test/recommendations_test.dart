import 'dart:convert';

import 'package:flutter/gestures.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/recommendations/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

class RecommendationTransport extends ApiTransport {
  bool adopted = false;
  final payload = {
    'id': 'template-1',
    'topic': 'english',
    'title': '英语学习',
    'goal': '积累词汇与表达',
    'tasks': [
      {
        'title': '复习单词',
        'estimated_minutes': 15,
        'steps': ['回忆旧词', '检查易错词'],
      },
    ],
    'estimated_minutes': 15,
    'reason': '与你的英语兴趣匹配。',
    'score': .8,
    'scores': {'content': 1.0},
    'contributor_count': 20,
    'source': 'community',
    'data_origin': 'simulated',
    'version': 1,
  };
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/adopt')) {
      adopted = true;
      return TransportResponse(
        200,
        jsonEncode({
          'list_id': 'list-1',
          'task_ids': ['task-1'],
          'template_id': 'template-1',
        }),
      );
    }
    return TransportResponse(
      200,
      jsonEncode(
        adopted
            ? []
            : [
                payload,
                {...payload, 'id': 'template-2', 'title': '阅读时光'},
                {...payload, 'id': 'template-3', 'title': '跑步准备'},
              ],
      ),
    );
  }

  @override
  Future<void> clear() async {}
  @override
  void close() {}
}

void main() {
  testWidgets('mouse wheel turns one full card over content and buttons', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1366, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        home: DiscoveryPage(
          api: ApiClient(transport: RecommendationTransport()),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 500));
    final pager = tester.widget<PageView>(find.byType(PageView));
    final overTitle = tester.getCenter(find.text('英语学习').hitTestable());

    for (var i = 0; i < 3; i++) {
      await tester.sendEventToBinding(
        PointerScrollEvent(
          kind: PointerDeviceKind.mouse,
          position: overTitle,
          scrollDelta: const Offset(0, 40),
        ),
      );
    }
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(pager.controller!.page, closeTo(1, .01));
    expect(find.text('阅读时光').hitTestable(), findsOneWidget);

    await tester.sendEventToBinding(
      PointerScrollEvent(
        kind: PointerDeviceKind.mouse,
        position: tester.getCenter(find.text('查看清单').hitTestable()),
        scrollDelta: const Offset(0, -40),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(pager.controller!.page, closeTo(0, .01));

    await tester.sendEventToBinding(
      PointerScrollEvent(
        kind: PointerDeviceKind.mouse,
        position: overTitle,
        scrollDelta: const Offset(80, 0),
      ),
    );
    await tester.pump(const Duration(milliseconds: 400));
    expect(pager.controller!.page, closeTo(0, .01));

    await tester.sendEventToBinding(
      PointerScrollEvent(
        kind: PointerDeviceKind.mouse,
        position: overTitle,
        scrollDelta: const Offset(0, -40),
      ),
    );
    await tester.pump(const Duration(milliseconds: 400));
    expect(pager.controller!.page, closeTo(0, .01));
    for (var page = 1; page <= 2; page++) {
      await tester.sendEventToBinding(
        PointerScrollEvent(
          kind: PointerDeviceKind.mouse,
          position: tester.getCenter(find.byType(PageView)),
          scrollDelta: const Offset(0, 40),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(pager.controller!.page, closeTo(page, .01));
    }
    await tester.sendEventToBinding(
      PointerScrollEvent(
        kind: PointerDeviceKind.mouse,
        position: tester.getCenter(find.byType(PageView)),
        scrollDelta: const Offset(0, 40),
      ),
    );
    await tester.pump(const Duration(milliseconds: 400));
    expect(pager.controller!.page, closeTo(2, .01));
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('vertical discovery cards open and adopt through the API', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(375, 812);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final transport = RecommendationTransport();
    await tester.pumpWidget(
      MaterialApp(
        home: DiscoveryPage(api: ApiClient(transport: transport)),
      ),
    );
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('英语学习').hitTestable(), findsOneWidget);
    await tester.drag(find.byType(PageView), const Offset(0, -550));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    // Finish the snap animation while the background continues animating.
    final pager = tester.widget<PageView>(find.byType(PageView));
    expect(pager.controller!.page, closeTo(1, .01));
    expect(find.text('阅读时光').hitTestable(), findsOneWidget);
    await tester.tap(find.text('查看清单').hitTestable());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('清单详情'), findsOneWidget);
    await tester.tap(find.text('加入我的列表'));
    await tester.pump(const Duration(milliseconds: 700));
    expect(transport.adopted, isTrue);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('landscape reduced-motion discovery stays inside the viewport', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(812, 375);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        home: MediaQuery(
          data: const MediaQueryData(disableAnimations: true),
          child: DiscoveryPage(
            api: ApiClient(transport: RecommendationTransport()),
          ),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 600));
    await tester.sendEventToBinding(
      PointerScrollEvent(
        kind: PointerDeviceKind.mouse,
        position: tester.getCenter(find.byType(PageView)),
        scrollDelta: const Offset(0, 40),
      ),
    );
    await tester.pump();
    final pager = tester.widget<PageView>(find.byType(PageView));
    expect(pager.controller!.page, closeTo(1, .01));
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
