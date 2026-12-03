import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'proactive_initiative_test.dart' as support;

class _HomeTransport extends support.InitiativeTransport {
  @override
  List<Map<String, dynamic>> get notices => const [
    {'kind': 'deadline', 'text': '「今天的报告」今天到期，可以先确认进展或安排下一步。'},
    {'kind': 'deadline', 'text': '「开会」已过截止 1 天，先挪个时间也好。'},
    {'kind': 'deadline', 'text': '「交房租」1 天后到期，提前留点时间。'},
  ];
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets('discussing a suggestion keeps the home and requires user send', (
    tester,
  ) async {
    final transport = _HomeTransport();
    await support.open(tester, transport);
    await tester.tap(find.text('一起理一下'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
    final composer = tester.widget<TextField>(find.byType(TextField).last);
    expect(composer.controller!.text, contains('今天的报告'));
    expect(transport.answers, isEmpty);
    expect(transport.calls.where((c) => c.startsWith('POST')), isEmpty);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('talk more keeps an existing draft and never opens planning', (
    tester,
  ) async {
    final transport = _HomeTransport();
    await support.open(tester, transport);
    await support.openQuestion(tester);
    await tester.enterText(find.byType(TextField).last, '我写到一半的话');
    await tester.ensureVisible(find.text('想多说几句'));
    await tester.tap(find.text('想多说几句'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
    final composer = tester.widget<TextField>(find.byType(TextField).last);
    expect(composer.controller!.text, '我写到一半的话');
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('home with three reminders fits narrow large text and desktop', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.textScaleFactorTestValue = 1.3;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    addTearDown(tester.view.resetDevicePixelRatio);
    addTearDown(tester.view.resetPhysicalSize);
    for (final width in [320.0, 390.0, 1280.0]) {
      tester.view.physicalSize = Size(width, 1000);
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(
            transport: _HomeTransport(),
            baseUrl: 'http://localhost',
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull, reason: 'width $width');
      expect(find.text('一起理一下'), findsOneWidget);
      await support.openHomeCard(tester, 'reminders');
      expect(find.text('「开会」已过截止 1 天，先挪个时间也好。'), findsOneWidget);
      expect(find.text('「交房租」1 天后到期，提前留点时间。'), findsOneWidget);
      expect(
        tester.takeException(),
        isNull,
        reason: 'reminders at width $width',
      );
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });
}
