import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/features/agent/public.dart';
import 'package:jiawoheng_client/features/life_capture/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';

import 'proactive_initiative_test.dart' show InitiativeTransport, openHomeCard;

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

  Future<void> select(WidgetTester tester, String id) =>
      openHomeCard(tester, id);

  testWidgets(
    'home stack keeps real reminders and shows a local fragment without a prompt or API',
    (tester) async {
      tester.view.physicalSize = const Size(375, 812);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = InitiativeTransport();
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('「实验报告」2 天后到期，提前留点时间。'), findsOneWidget);
      expect(find.byType(DemoLifeFragmentCard), findsOneWidget);
      expect(
        tester
            .widget<DemoLifeFragmentCard>(find.byType(DemoLifeFragmentCard))
            .active,
        false,
      );
      expect(find.byType(ChoiceChip), findsNothing);
      expect(find.text('关心一下'), findsNothing);
      await select(tester, 'fragment');
      expect(find.byType(DemoLifeFragmentCard), findsOneWidget);
      expect(find.text('72 → 105 次/分'), findsOneWidget);
      expect(find.textContaining('前生成'), findsOneWidget);
      final transcribe = find.text('转写');
      await tester.ensureVisible(transcribe);
      await tester.tap(transcribe);
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.text('转写'), findsNothing);
      expect(find.text('【模拟转写】今天先完成英语复习，再整理阅读笔记。'), findsOneWidget);
      expect(
        transport.calls.where(
          (call) => call.contains('/integrations/life-capture'),
        ),
        isEmpty,
      );
      await select(tester, 'notice');
      final note = tester.widget<RecordingNote>(
        find.byType(RecordingNote, skipOffstage: false),
      );
      expect(note.active, false);
      await select(tester, 'fragment');
      expect(find.text('【模拟转写】今天先完成英语复习，再整理阅读笔记。'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets(
    'swipe and buttons change one card, while a question draft survives switching',
    (tester) async {
      final transport = InitiativeTransport()..questionId = 'q3';
      final controller = AgentController(
        ApiClient(transport: transport, baseUrl: 'https://app.local'),
        userId: 'stack-draft',
      );
      await controller.load();
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: Scaffold(
            body: AgentPage(controller: controller, navigate: (_) {}),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await select(tester, 'question');
      await tester.enterText(
        find.widgetWithText(TextField, '一句话就好'),
        '把今天的想法记住',
      );
      await select(tester, 'fragment');
      await tester.drag(
        find.text('你心跳突然加快，我已经帮你记录当时的录音。'),
        const Offset(-180, 0),
      );
      await tester.pumpAndSettle();
      expect(find.text('「实验报告」2 天后到期，提前留点时间。'), findsOneWidget);
      final next = find.byTooltip('下一张卡片');
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(find.widgetWithText(TextField, '一句话就好'), findsOneWidget);
      expect(
        tester
            .widget<TextField>(find.widgetWithText(TextField, '一句话就好'))
            .controller!
            .text,
        '把今天的想法记住',
      );
      expect(transport.answers, isEmpty);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
      controller.dispose();
    },
  );

  for (final size in [const Size(375, 812), const Size(844, 390)]) {
    testWidgets('fragment fits $size with large type and reduced motion', (
      tester,
    ) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final controller = AgentController(
        ApiClient(
          transport: InitiativeTransport(),
          baseUrl: 'https://app.local',
        ),
        userId: 'large-$size',
      );
      await controller.load();
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: MediaQuery(
            data: MediaQueryData(
              size: size,
              textScaler: TextScaler.linear(2),
              disableAnimations: true,
            ),
            child: Scaffold(
              body: AgentPage(controller: controller, navigate: (_) {}),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await select(tester, 'fragment');
      await tester.ensureVisible(find.text('转写'));
      expect(tester.takeException(), isNull);
      expect(
        tester.widget<RecordingNote>(find.byType(RecordingNote)).active,
        true,
      );
      await tester.pumpWidget(const SizedBox());
      controller.dispose();
    });
  }
}
