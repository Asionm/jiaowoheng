import 'dart:convert';
import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/planning/public.dart';
import 'package:jiawoheng_client/features/life_capture/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';

import 'client_test.dart' show FakeTransport;
import 'life_capture_test.dart' show FakeCapture, clip;

class RecordingTransport extends FakeTransport {
  RecordingTransport() {
    loggedIn = true;
  }
  Map<String, dynamic>? attachment;
  int uploads = 0, registrations = 0;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (!uri.path.contains('/life-capture/')) {
      return super.send(method, uri, body);
    }
    Object value = [];
    if (uri.path.endsWith('/status')) {
      value = {
        'transcription_ready': true,
        'demo_mode': true,
        'processor': 'https://asr.local',
        'retains_audio': false,
      };
    } else if (uri.path.endsWith('/tasks')) {
      if (method == 'POST') {
        registrations++;
        attachment = {
          ...(body as Map<String, dynamic>),
          'task_id': 't',
          'record': null,
        };
        tasks.add({
          'id': 't',
          'title': '【模拟】录音待办',
          'due_at': null,
          'estimated_minutes': null,
          'status': 'pending',
          'important': false,
          'version': 1,
          'created_at': DateTime.now().toUtc().toIso8601String(),
        });
        value = attachment!;
      } else {
        value = attachment == null ? [] : [attachment];
      }
    } else if (uri.path.endsWith('/transcribe')) {
      uploads++;
      final data = body as Map<String, dynamic>;
      value = {
        ...data,
        'id': 'r',
        'transcript': '【模拟转写】今天先完成英语复习，再整理阅读笔记。',
        'review_status': 'needs_review',
        'version': 1,
        'created_at': DateTime.now().toUtc().toIso8601String(),
      };
      attachment!['record'] = value;
    }
    return TransportResponse(200, jsonEncode(value));
  }
}

class DelayedRecordingTransport extends RecordingTransport {
  Completer<TransportResponse>? pendingSnapshot;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) {
    if (method == 'GET' &&
        uri.path.endsWith('/life-capture/tasks') &&
        pendingSnapshot != null) {
      final pending = pendingSnapshot!;
      pendingSnapshot = null;
      return pending.future;
    }
    return super.send(method, uri, body);
  }
}

void main() {
  setUpAll(tzdata.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  test('partial sync still refreshes successful tasks and retries only the failed clip', () async {
    final first = clip();
    final second = LocalClip(
      id: 'second',
      occurredAt: first.occurredAt,
      duration: 45,
      baseline: 72,
      peak: 105,
      origin: 'user',
    );
    final local = FakeCapture()..rows.addAll([first, second]);
    final transport = FakeTransport();
    final saved = <Map<String, dynamic>>[];
    var fail = true, updates = 0, posts = 0;
    transport.handler = (method, uri, body) async {
      if (uri.path.endsWith('/status')) {
        return const TransportResponse(
          200,
          '{"transcription_ready":true,"demo_mode":false,"processor":"local","retains_audio":false}',
        );
      }
      if (method == 'POST') {
        posts++;
        final data = body as Map<String, dynamic>;
        if (data['clip_id'] == 'second' && fail) {
          return const TransportResponse(503, '{}');
        }
        final a = {...data, 'task_id': data['clip_id'], 'record': null};
        saved.add(a);
        return TransportResponse(200, jsonEncode(a));
      }
      return TransportResponse(200, jsonEncode(saved));
    };
    final store = RecordingTodoStore(
      api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
      userId: 'u',
      platform: local,
      onTasksChanged: () => updates++,
    );
    await store.refresh(force: true);
    expect(store.attachments.length, 1);
    expect(updates, 1);
    fail = false;
    await store.refresh(force: true);
    expect(posts, 3);
    expect(updates, 2);
    store.dispose();
  });
  test('remote new tasks notify the existing planning list after its initial snapshot', () async {
    final transport = RecordingTransport();
    var updates = 0;
    final store = RecordingTodoStore(
      api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
      userId: 'u',
      platform: FakeCapture(),
      onTasksChanged: () => updates++,
    );
    await store.refresh(force: true);
    transport.attachment = {
      'task_id': 'remote',
      'clip_id': clip().id,
      'occurred_at': clip().occurredAt,
      'duration_seconds': 45,
      'baseline_bpm': 72,
      'peak_bpm': 105,
      'data_origin': 'user',
      'record': null,
    };
    await store.refresh(force: true);
    expect(store.attachments.containsKey('remote'), true);
    expect(updates, 1);
    await store.refresh(force: true);
    expect(updates, 1);
    store.dispose();
  });
  test(
    'a requested refresh is not discarded while an older refresh is in flight',
    () async {
      final pending = Completer<TransportResponse>();
      var reads = 0;
      final transport = FakeTransport()
        ..handler = (method, uri, body) async {
          if (uri.path.endsWith('/status')) {
            return const TransportResponse(
              200,
              '{"transcription_ready":true,"demo_mode":false,"processor":"local","retains_audio":false}',
            );
          }
          if (++reads == 1) return pending.future;
          return const TransportResponse(200, '[]');
        };
      final store = RecordingTodoStore(
        api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
        userId: 'u',
        platform: FakeCapture(),
      );
      final initial = store.refresh(force: true);
      await Future<void>.delayed(Duration.zero);
      final requested = store.refresh(force: true);
      pending.complete(const TransportResponse(200, '[]'));
      await initial;
      await requested;
      expect(reads, 2);
      store.dispose();
    },
  );
  test(
    'metadata sync creates one ordinary todo and never reads audio',
    () async {
      final local = FakeCapture()..rows.add(clip());
      final transport = RecordingTransport();
      final store = RecordingTodoStore(
        api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
        userId: 'u',
        platform: local,
      );
      await store.refresh(force: true);
      await store.refresh(force: true);
      expect(transport.registrations, 1);
      expect(local.reads, 0);
      expect(store.attachments.keys, ['t']);
      local.rows.clear();
      await store.refresh(force: true);
      expect(store.localClip(clip().id), isNull);
      store.dispose();
    },
  );
  test('another demo device uses only the public synthetic sample', () async {
    final transport = RecordingTransport()
      ..attachment = {
        'task_id': 't',
        'clip_id': clip().id,
        'occurred_at': clip().occurredAt,
        'duration_seconds': 4.04,
        'baseline_bpm': 72,
        'peak_bpm': 105,
        'data_origin': 'simulated',
        'record': null,
      };
    final store = RecordingTodoStore(
      api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
      userId: 'u',
      platform: FakeCapture(),
    );
    await store.refresh(force: true);
    expect(store.localClip(clip().id)!.simulated, true);
    expect(transport.registrations, 0);
    store.dispose();
  });
  testWidgets(
    'an older polling response cannot erase a just-saved transcript',
    (tester) async {
      final transport = DelayedRecordingTransport();
      final store = RecordingTodoStore(
        api: ApiClient(transport: transport, baseUrl: 'https://app.local'),
        userId: 'u',
        platform: FakeCapture()..rows.add(clip()),
      );
      await store.refresh(force: true);
      final snapshot = jsonEncode([transport.attachment]);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: RecordingTodoAttachment(
              store: store,
              taskId: 't',
              timezone: 'Asia/Shanghai',
            ),
          ),
        ),
      );
      final waiting = Completer<TransportResponse>();
      transport.pendingSnapshot = waiting;
      final polling = store.refresh(force: true);
      await tester.pump();
      await tester.tap(find.text('转写'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('确认上传转写'));
      await tester.pumpAndSettle();
      expect(store.attachments['t']!.record, isNotNull);
      waiting.complete(TransportResponse(200, snapshot));
      await tester.pumpAndSettle();
      await polling;
      expect(store.attachments['t']!.record, isNotNull);
      expect(find.text('转写'), findsNothing);
      expect(transport.uploads, 1);
      await tester.pumpWidget(const SizedBox());
      store.dispose();
    },
  );
  testWidgets(
    'recording appears in existing plan; confirmation replaces button with text without new page',
    (tester) async {
      debugDefaultTargetPlatformOverride = TargetPlatform.linux;
      addTearDown(() => debugDefaultTargetPlatformOverride = null);
      final local = CapturePlatform.forAccount(
        'https://app.local',
        'audio-todo-test',
      )..loadDemo();
      addTearDown(() async {
        for (final c in await local.clips()) {
          await local.delete(c);
        }
      });
      final transport = RecordingTransport();
      final api = ApiClient(transport: transport, baseUrl: 'https://app.local');
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: Scaffold(
            body: PlanningPage(
              api: api,
              timezone: 'Asia/Shanghai',
              userId: 'audio-todo-test',
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(await local.clips(), hasLength(1));
      expect(find.textContaining('录音待办暂未同步'), findsNothing);
      expect(transport.registrations, 1);
      expect(find.byType(RecordingNote), findsOneWidget);
      await tester.scrollUntilVisible(
        find.text('转写'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      expect(find.text('生活记录'), findsNothing);
      expect(find.text('生活卡片'), findsNothing);
      expect(find.text('一键生成计划'), findsNothing);
      expect(transport.tasks.length, 1);
      expect(
        tester.state<NavigatorState>(find.byType(Navigator).first).canPop(),
        false,
      );
      await tester.tap(find.text('转写'));
      await tester.pumpAndSettle();
      expect(transport.uploads, 0);
      await tester.tap(find.text('取消'));
      await tester.pumpAndSettle();
      expect(transport.uploads, 0);
      await tester.tap(find.text('转写'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, '确认模拟转写'));
      await tester.pumpAndSettle();
      expect(transport.uploads, 1);
      expect(find.text('转写'), findsNothing);
      expect(find.text('【模拟转写】今天先完成英语复习，再整理阅读笔记。'), findsOneWidget);
      expect(transport.tasks.length, 1);
      expect(
        tester.state<NavigatorState>(find.byType(Navigator).first).canPop(),
        false,
      );
      expect(tester.takeException(), isNull);
      transport.attachment!['record'] = {
        ...(transport.attachment!['record'] as Map<String, dynamic>),
        'transcript': '来自另一设备的已核对文字',
        'version': 2,
      };
      final manualRefresh = tester
          .widget<RefreshIndicator>(find.byType(RefreshIndicator))
          .onRefresh();
      await tester.pumpAndSettle();
      await manualRefresh;
      await tester.pumpAndSettle();
      expect(find.text('来自另一设备的已核对文字'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    },
  );
}
