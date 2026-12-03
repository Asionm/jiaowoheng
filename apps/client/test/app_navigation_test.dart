import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/app/start_location.dart';
import 'package:jiawoheng_client/features/health/public.dart';
import 'package:jiawoheng_client/features/journal/public.dart';
import 'package:jiawoheng_client/features/wearable/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';

import 'client_test.dart' show FakeTransport;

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

  FakeTransport transport() => FakeTransport()
    ..loggedIn = true
    ..tasks.add({
      'id': 'audio-task',
      'title': '【模拟】录音待办',
      'due_at': null,
      'estimated_minutes': null,
      'status': 'pending',
      'important': false,
      'version': 1,
      'created_at': '2026-11-22T00:00:00Z',
    });
  const target = AppStartLocation(section: AppSection.planning, allTasks: true);

  test('public site app links open login or registration without losing deep links', () {
    final login = AppStartLocation.fromUri(Uri.parse('https://app.local/app'));
    expect(login.showLogin, true);
    expect(login.registering, false);
    final register = AppStartLocation.fromUri(
      Uri.parse('https://app.local/app?auth=register&page=planning&view=all'),
    );
    expect(register.showLogin, true);
    expect(register.registering, true);
    expect(register.allTasks, true);
    expect(
      AppStartLocation.fromUri(Uri.parse('https://app.local/')).showLogin,
      false,
    );
  });

  testWidgets(
    'registration entry survives the initial anonymous session check',
    (tester) async {
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(
            transport: FakeTransport(),
            baseUrl: 'https://app.local',
          ),
          startLocation: const AppStartLocation(
            showLogin: true,
            registering: true,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('注册并进入'), findsOneWidget);
      expect(find.text('无需手机号、邮箱或验证码'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    },
  );

  test('entry targets are bounded and preserve the default watch home', () {
    final normal = AppStartLocation.fromUri(
      Uri.parse('https://app.local/?preview=watch'),
    );
    expect(normal.watchPage, 'home');
    final unknown = AppStartLocation.fromUri(
      Uri.parse('https://app.local/?page=unexpected&view=all'),
    );
    expect(unknown.phoneIndex, 0);
    expect(unknown.allTasks, false);
    final planning = AppStartLocation.fromUri(
      Uri.parse('https://app.local/?page=planning&view=all'),
    );
    expect(planning.phoneIndex, 1);
    expect(planning.watchPage, 'plan');
    expect(planning.allTasks, true);
  });

  testWidgets(
    'real navigation has four icons, switches features, and retains the all-tasks entry',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport(), baseUrl: 'https://app.local'),
          startLocation: target,
        ),
      );
      await tester.pumpAndSettle();
      final nav = find.byType(NavigationBar);
      expect(tester.widget<NavigationBar>(nav).selectedIndex, 1);
      expect(find.text('【模拟】录音待办'), findsOneWidget);
      expect(
        find.descendant(of: nav, matching: find.byType(Icon)).evaluate().length,
        greaterThanOrEqualTo(4),
      );
      Future<void> open(String label) async {
        await tester.tap(find.descendant(of: nav, matching: find.text(label)));
        await tester.pumpAndSettle();
      }

      await open('Agent');
      expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
      await open('健康');
      expect(find.byType(HealthPage), findsOneWidget);
      await open('我的');
      expect(find.byType(MinePage), findsOneWidget);
      await open('计划');
      expect(tester.widget<NavigationBar>(nav).selectedIndex, 1);
      expect(find.text('【模拟】录音待办'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets('the same app entry opens the real watch planning page', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(402, 476);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: transport(), baseUrl: 'https://app.local'),
        startLocation: target,
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(WatchShell), findsOneWidget);
    expect(
      find.descendant(of: find.byType(AppBar), matching: find.text('计划')),
      findsOneWidget,
    );
    expect(find.text('【模拟】录音待办'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
