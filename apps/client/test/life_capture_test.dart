import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:jiawoheng_client/app/app.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/life_capture/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';
import 'package:jiawoheng_client/shared/ui/watch_layout.dart';

import 'client_test.dart' show FakeTransport;

class FakeCapture extends CapturePlatform {
  FakeCapture() : super('capture-test');
  bool active = false, supported = true;
  int starts = 0, reads = 0, stops = 0;
  final rows = <LocalClip>[];
  @override
  Future<CaptureStatus> status() async => CaptureStatus(
    native: true,
    heartSensor: supported,
    microphone: true,
    active: active,
    message: active ? '录音中' : '已暂停',
  );
  @override
  Future<List<LocalClip>> clips() async => rows.toList();
  @override
  Future<void> start() async {
    starts++;
    active = true;
  }

  @override
  Future<void> stop() async {
    stops++;
    active = false;
  }

  @override
  Future<Uint8List> audio(LocalClip clip) async {
    reads++;
    return Uint8List.fromList([1, 2]);
  }

  @override
  Future<void> mark(LocalClip clip, String serverId) async {
    clip.serverId = serverId;
  }

  @override
  Future<void> delete(LocalClip clip) async {
    rows.remove(clip);
  }

  @override
  Future<void> stopPlayback() async {}
}

LocalClip clip() => LocalClip(
  id: 'a15ee172-3a93-4610-84a6-807f0bc8548e',
  occurredAt: '2026-11-21T12:00:00Z',
  duration: 45,
  baseline: 72,
  peak: 105,
  origin: 'user',
);

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  Future<void> show(
    WidgetTester tester,
    FakeCapture local, {
    bool watch = false,
  }) async {
    final transport = FakeTransport()
      ..handler = (_, _, _) async => const TransportResponse(
        200,
        '{"transcription_ready":false,"demo_mode":false,"processor":"unconfigured","retains_audio":false}',
      );
    await tester.pumpWidget(
      MaterialApp(
        theme: appTheme(),
        home: WatchLayout(
          enabled: watch,
          child: LifeCapturePage(
            api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
            userId: 'u',
            platform: local,
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets(
    'settings starts only after explicit consent and contains no history feature',
    (tester) async {
      final local = FakeCapture();
      await show(tester, local);
      expect(find.text('生活记录'), findsNothing);
      expect(find.text('本地片段'), findsNothing);
      await tester.tap(find.text('开启录音'));
      await tester.pumpAndSettle();
      expect(local.starts, 0);
      await tester.tap(find.text('取消'));
      await tester.pumpAndSettle();
      expect(local.starts, 0);
      await tester.tap(find.text('开启录音'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('确认开启'));
      await tester.pumpAndSettle();
      expect(local.starts, 1);
      await tester.tap(find.text('暂停录音'));
      await tester.pumpAndSettle();
      expect(local.stops, 1);
      await tester.pumpWidget(const SizedBox());
    },
  );
  for (final size in [const Size(186, 215), const Size(201, 238)]) {
    testWidgets('recording settings fit watch $size', (tester) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      tester.platformDispatcher.textScaleFactorTestValue = 1.2;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await show(tester, FakeCapture(), watch: true);
      await tester.scrollUntilVisible(find.text('开启录音'), 90);
      await tester.pumpAndSettle();
      await tester.tap(find.text('开启录音'));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('取消'),
        100,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.tap(find.text('取消'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    });
  }
  testWidgets('an expired account session stops its native recording', (
    tester,
  ) async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    final methods = <MethodCall>[];
    const channel = MethodChannel('jiawoheng/life_capture');
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (
      call,
    ) async {
      methods.add(call);
      return null;
    });
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        channel,
        null,
      ),
    );
    final transport = FakeTransport()..loggedIn = true;
    final api = ApiClient(transport: transport, baseUrl: 'https://app.local');
    await tester.pumpWidget(JiawohengApp(api: api));
    await tester.pumpAndSettle();
    unawaited(
      tester
          .state<NavigatorState>(find.byType(Navigator).first)
          .push<void>(
            MaterialPageRoute(
              builder: (_) =>
                  const Scaffold(body: Text('Private capture route')),
            ),
          ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Private capture route'), findsOneWidget);
    transport.handler = (_, _, _) async =>
        const TransportResponse(401, '{"error":{"message":"请先登录"}}');
    await expectLater(api.request('/private'), throwsA(isA<ApiException>()));
    await tester.pumpAndSettle();
    expect(find.text('Private capture route'), findsNothing);
    expect(
      methods
          .where((c) => c.method == 'stop')
          .map((c) => (c.arguments as Map)['owner']),
      contains('https://app.local|u'),
    );
    await tester.pumpWidget(const SizedBox());
  });
  test('demo samples stay scoped to account and server', () async {
    final one = CapturePlatform.forAccount('https://a.local', 'one');
    final two = CapturePlatform.forAccount('https://a.local', 'two');
    final other = CapturePlatform.forAccount('https://b.local', 'one');
    one.loadDemo();
    expect((await one.clips()).single.simulated, true);
    expect(await two.clips(), isEmpty);
    expect(await other.clips(), isEmpty);
    final sample = (await one.clips()).single;
    final wav = await one.audio(sample);
    expect(ascii.decode(wav.sublist(0, 4)), 'RIFF');
    await one.delete(sample);
    expect(await one.clips(), isEmpty);
  });
}
