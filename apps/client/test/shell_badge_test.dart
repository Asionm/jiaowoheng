import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

import 'client_test.dart' as support;

/// 只需要一个会回答逾期条数的后端：角标读 /planning/summary，和计划页同一个接口。
class BadgeTransport extends support.FakeTransport {
  BadgeTransport({required this.overdue}) {
    loggedIn = true;
  }
  int overdue;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/planning/summary')) {
      return TransportResponse(
        200,
        jsonEncode({
          'date': '2026-11-19',
          'timezone': 'Asia/Shanghai',
          'open_today': 1,
          'overdue': overdue,
          'important_open': 0,
          'unscheduled': 0,
        }),
      );
    }
    return super.send(method, uri, body);
  }
}

Future<void> showApp(WidgetTester tester, BadgeTransport transport) async {
  tester.view.physicalSize = const Size(390, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    JiawohengApp(
      api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
    ),
  );
  await tester.pumpAndSettle();
}

final nav = find.byType(NavigationBar);

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets(
    'the planning tab wears the overdue count before the page opens',
    (tester) async {
      await showApp(tester, BadgeTransport(overdue: 3));
      // 停在 Agent 页也看得见：角标是 shell 自己取的，不依赖计划页挂载。
      expect(
        find.descendant(of: nav, matching: find.byType(Badge)),
        findsOneWidget,
      );
      expect(
        find.descendant(of: find.byType(Badge), matching: find.text('3')),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a clear backlog leaves the tab icon alone', (tester) async {
    await showApp(tester, BadgeTransport(overdue: 0));
    expect(
      find.descendant(of: nav, matching: find.byType(Badge)),
      findsNothing,
    );
  });

  testWidgets(
    'opening the planning page pushes its fresh count back to the tab',
    (tester) async {
      final transport = BadgeTransport(overdue: 3);
      await showApp(tester, transport);
      transport.overdue = 0;
      await tester.tap(find.descendant(of: nav, matching: find.text('计划')));
      await tester.pumpAndSettle();
      // 页面里把逾期的办完，红点不该留在导航上继续催。
      expect(
        find.descendant(of: nav, matching: find.byType(Badge)),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );
}
