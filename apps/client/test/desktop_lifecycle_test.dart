import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/features/desktop/public.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:jiawoheng_client/shared/ui/components.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'desktop_bridge_test.dart' as support;

class LifecycleTransport extends support.BridgeTransport {
  LifecycleTransport({super.state = 'succeeded', this.failDelete = false});
  final bool failDelete;
  bool deleted = false;
  int deletes = 0;

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/bridge/tasks/t1') && method == 'DELETE') {
      deletes++;
      if (failDelete) {
        return TransportResponse(500, jsonEncode({'detail': '删除失败，请重试'}));
      }
      deleted = true;
      return const TransportResponse(204, '');
    }
    if (uri.path.endsWith('/bridge/tasks') && method == 'GET') {
      // 故意模拟未遵循 active 过滤的旧服务，首页仍不能展示终态任务。
      return support.ok(deleted ? [] : [task]);
    }
    return super.send(method, uri, body);
  }
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets('idle workspace refreshes online status and keeps task history', (
    tester,
  ) async {
    support.phoneSurface(tester);
    final transport = LifecycleTransport();
    await support.pumpBridge(
      tester,
      DesktopPage(
        api: support.bridgeClient(transport),
        timezone: 'Asia/Shanghai',
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('1 台电脑在线'), findsOneWidget);
    expect(find.text('当前服务器：http://localhost'), findsOneWidget);
    transport.revoked = true;
    await tester.pump(const Duration(seconds: 13));
    await tester.pumpAndSettle();
    expect(find.text('0 台电脑在线'), findsOneWidget);
    expect(find.text('修掉 CI 偶发失败'), findsOneWidget);
    await support.teardown(tester);
  });

  testWidgets('settings refreshes an idle desktop connection', (tester) async {
    support.phoneSurface(tester);
    final transport = LifecycleTransport();
    await tester.pumpWidget(JiawohengApp(api: support.bridgeClient(transport)));
    await tester.pumpAndSettle();
    await tester.tap(
      find.descendant(
        of: find.byType(NavigationBar),
        matching: find.text('我的'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.descendant(
        of: find.widgetWithText(PageTabs, '设置'),
        matching: find.text('设置'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('1/1 台电脑在线 · 0 个任务进行中'), findsOneWidget);
    transport.revoked = true;
    await tester.pump(const Duration(seconds: 13));
    await tester.pumpAndSettle();
    expect(find.text('还没有配对的电脑，在电脑上登录「交我衡」后出现'), findsOneWidget);
    await support.teardown(tester);
  });

  for (final state in ['succeeded', 'failed', 'cancelled', 'expired']) {
    testWidgets('home hides the entire progress card for $state', (
      tester,
    ) async {
      support.phoneSurface(tester);
      await tester.pumpWidget(
        JiawohengApp(
          api: support.bridgeClient(LifecycleTransport(state: state)),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('电脑任务进行中'), findsNothing);
      expect(find.text('修掉 CI 偶发失败'), findsNothing);
      expect(find.byTooltip('任务工作台'), findsOneWidget);
      await support.teardown(tester);
    });
  }

  testWidgets('active card disappears after returning from a completed task', (
    tester,
  ) async {
    support.phoneSurface(tester);
    final transport = LifecycleTransport(state: 'running');
    await tester.pumpWidget(JiawohengApp(api: support.bridgeClient(transport)));
    await tester.pumpAndSettle();
    expect(find.text('电脑任务进行中'), findsOneWidget);
    transport.state = 'succeeded';
    await tester.tap(find.text('修掉 CI 偶发失败'));
    await tester.pumpAndSettle();
    expect(find.text('执行报告'), findsOneWidget);
    tester.state<NavigatorState>(find.byType(Navigator).last).pop();
    await tester.pumpAndSettle();
    expect(find.text('电脑任务进行中'), findsNothing);
    await support.teardown(tester);
  });

  for (final fail in [false, true]) {
    testWidgets(
      'list deletion confirms and ${fail ? 'retains failed record' : 'removes record'}',
      (tester) async {
        support.phoneSurface(tester);
        final transport = LifecycleTransport(failDelete: fail);
        await support.pumpBridge(
          tester,
          DesktopPage(
            api: support.bridgeClient(transport),
            timezone: 'Asia/Shanghai',
          ),
        );
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.byTooltip('任务操作'));
        await tester.tap(find.byTooltip('任务操作'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('删除任务记录'));
        await tester.pumpAndSettle();
        expect(transport.deletes, 0);
        expect(find.textContaining('关联的待办和电脑上的文件都会保留'), findsOneWidget);
        await tester.tap(find.text('保留任务'));
        await tester.pumpAndSettle();
        expect(transport.deletes, 0);
        await tester.tap(find.byTooltip('任务操作'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('删除任务记录'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('确认删除'));
        await tester.pumpAndSettle();
        expect(transport.deletes, 1);
        expect(find.text('修掉 CI 偶发失败'), fail ? findsOneWidget : findsNothing);
        expect(tester.takeException(), isNull);
        await support.teardown(tester);
      },
    );
  }

  testWidgets('detail deletion returns to the refreshed task list', (
    tester,
  ) async {
    support.phoneSurface(tester);
    final transport = LifecycleTransport();
    await support.pumpBridge(
      tester,
      DesktopPage(
        api: support.bridgeClient(transport),
        timezone: 'Asia/Shanghai',
      ),
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('修掉 CI 偶发失败'));
    await tester.tap(find.text('修掉 CI 偶发失败'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('删除任务记录'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认删除'));
    await tester.pumpAndSettle();
    expect(find.text('任务工作台'), findsOneWidget);
    expect(find.text('修掉 CI 偶发失败'), findsNothing);
    expect(transport.deletes, 1);
    await support.teardown(tester);
  });
}
