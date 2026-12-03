import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/features/wearable/public.dart';
import 'package:jiawoheng_client/features/agent/public.dart'
    show CompactAgentPage;
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

import 'client_test.dart' show FakeTransport;
import 'recommendations_test.dart' show RecommendationTransport;
import 'agent_actions_test.dart' show ActionTransport;

class WatchTransport extends FakeTransport {
  final recommendations = RecommendationTransport();
  Map<String, dynamic>? adoption;
  Map<String, dynamic>? completed;
  Map<String, dynamic>? checkin;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.contains('/agent/recommendations')) {
      if (method == 'POST') adoption = Map<String, dynamic>.from(body as Map);
      return recommendations.send(method, uri, body);
    }
    if (method == 'PATCH' && uri.path.contains('/planning/tasks/')) {
      completed = Map<String, dynamic>.from(body as Map);
      tasks.clear();
      return const TransportResponse(200, '{}');
    }
    if (method == 'POST' && uri.path.endsWith('/health/checkins')) {
      checkin = Map<String, dynamic>.from(body as Map);
      return TransportResponse(201, jsonEncode(checkin));
    }
    return super.send(method, uri, body);
  }
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() {
    FlutterSecureStorage.setMockInitialValues({});
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('jiawoheng/device'),
          (call) async => false,
        );
  });
  tearDown(
    () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('jiawoheng/device'),
          null,
        ),
  );
  test('watch uses logical viewport plus native device identity', () {
    expect(useWatchLayout(const Size(186, 215)), isTrue);
    expect(useWatchLayout(const Size(201, 238)), isTrue);
    expect(useWatchLayout(const Size(402, 476), watchDevice: true), isTrue);
    expect(useWatchLayout(const Size(390, 844)), isFalse);
    expect(useWatchLayout(const Size(390, 300)), isFalse);
  });

  for (final size in [const Size(372, 430), const Size(402, 476)]) {
    testWidgets(
      'watch ${size.width} completes a task and records a self report',
      (tester) async {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 2;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final transport = WatchTransport()..loggedIn = true;
        transport.tasks.add({
          'id': 'task',
          'title': '读一小段英文并记下新的词语',
          'status': 'pending',
          'important': false,
          'version': 7,
          'created_at': '2026-11-21T00:00:00Z',
        });
        await tester.pumpWidget(
          JiawohengApp(
            api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.byKey(const ValueKey('watch-shell')), findsOneWidget);
        await tester.ensureVisible(find.text('计划'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('计划'));
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.byType(Checkbox));
        await tester.pumpAndSettle();
        await tester.tap(find.byType(Checkbox));
        await tester.pumpAndSettle();
        expect(transport.completed, {'status': 'completed', 'version': 7});
        await tester.tap(find.byTooltip('回到首页'));
        await tester.pumpAndSettle();
        await tester.scrollUntilVisible(
          find.text('健康'),
          60,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('健康'));
        await tester.pumpAndSettle();
        expect(find.text('设备记录'), findsNothing);
        await tester.scrollUntilVisible(
          find.text('保存打卡'),
          60,
          scrollable: find.byType(Scrollable).first,
        );
        expect(
          tester
              .widget<FilledButton>(find.widgetWithText(FilledButton, '保存打卡'))
              .onPressed,
          isNull,
        );
        await tester.scrollUntilVisible(
          find.byType(DropdownButtonFormField<int>),
          60,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byType(DropdownButtonFormField<int>));
        await tester.pumpAndSettle();
        await tester.scrollUntilVisible(
          find.text('3 / 5').last,
          48,
          scrollable: find.byType(Scrollable).last,
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('3 / 5').last);
        await tester.pumpAndSettle();
        await tester.scrollUntilVisible(
          find.text('保存打卡'),
          60,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('保存打卡'));
        await tester.pumpAndSettle();
        expect(transport.checkin?.containsKey('sleep_hours'), isFalse);
        expect(transport.checkin?['energy_rating'], 3);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }

  testWidgets(
    'native watch switches even when configured with a wide logical display',
    (tester) async {
      const channel = MethodChannel('jiawoheng/device');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        channel,
        (call) async => true,
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          channel,
          null,
        ),
      );
      tester.view.physicalSize = const Size(402, 476);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = FakeTransport()..loggedIn = true;
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('watch-shell')), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('watch focus uses the existing pause and cancellation flow', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(402, 476);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final transport = FakeTransport()..loggedIn = true;
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('计划'));
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('专注 15 分钟'),
      70,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(find.text('专注 15 分钟'));
    await tester.pumpAndSettle();
    expect(find.text('15:00'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('暂停'),
      60,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.tap(find.text('暂停'));
    await tester.pumpAndSettle();
    expect(find.text('继续'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('放弃'),
      60,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.tap(find.text('放弃'));
    await tester.pumpAndSettle();
    expect(find.text('15:00'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('watch login scrolls around the keyboard and larger text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(372, 430);
    tester.view.devicePixelRatio = 2;
    tester.view.viewInsets = const FakeViewPadding(bottom: 160);
    tester.platformDispatcher.textScaleFactorTestValue = 1.3;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetViewInsets);
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: FakeTransport(), baseUrl: 'http://localhost'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('进入交我衡'),
      80,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('进入交我衡').hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('watch inspiration confirms adoption with the shared contract', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(402, 476);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final transport = WatchTransport()..loggedIn = true;
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('计划'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('去找灵感'));
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('查看清单').first,
      60,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('查看清单').first);
    await tester.pumpAndSettle();
    expect(transport.adoption, isNull);
    await tester.scrollUntilVisible(
      find.text('加入我的列表'),
      60,
      scrollable: find.byType(Scrollable).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('加入我的列表'));
    await tester.pumpAndSettle();
    expect(transport.adoption?['title'], '英语学习');
    expect(transport.adoption?['version'], 1);
    expect((transport.adoption?['request_id'] as String).isNotEmpty, isTrue);
    expect((transport.adoption?['tasks'] as List).single['steps'], [
      '回忆旧词',
      '检查易错词',
    ]);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'watch Agent keeps execution behind its existing confirmation card',
    (tester) async {
      tester.view.physicalSize = const Size(372, 430);
      tester.view.devicePixelRatio = 2;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = ActionTransport();
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('Agent'),
        60,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Agent'));
      await tester.pumpAndSettle();
      expect(find.byType(CompactAgentPage), findsOneWidget);
      final button = find.widgetWithText(FilledButton, '开始专注');
      expect(transport.confirmed, isFalse);
      await tester.scrollUntilVisible(
        button,
        60,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(transport.confirmed, isTrue);
      expect(find.text('正在专注'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.scrollUntilVisible(
        find.text('放弃'),
        60,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('放弃'));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
