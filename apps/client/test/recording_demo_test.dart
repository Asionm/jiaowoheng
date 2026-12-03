import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'package:jiawoheng_client/features/life_capture/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';

import 'client_test.dart' show FakeTransport;
import 'life_capture_test.dart' show FakeCapture;

void main() {
  setUpAll(tz.initializeTimeZones);

  test(
    'recording fixtures persist across frames without any server request',
    () async {
      final live = FakeTransport()..loggedIn = true;
      ApiClient frame() => ApiClient(
        transport: RecordingDemoTransport(live, sample: 'shared-test'),
        baseUrl: 'https://app.local',
      );
      final api = frame();
      final rows = await api.list('/planning/tasks?status=pending');
      final task = Task.fromJson(rows.single as Map<String, dynamic>);
      expect(task.title, contains('【模拟】'));
      await api.object(
        '/planning/tasks/${task.id}',
        method: 'PATCH',
        body: {'version': 1, 'important': true},
      );
      final second = frame();
      expect((await second.list('/planning/tasks')).single['important'], true);
      await expectLater(
        api.object(
          '/integrations/life-capture/transcribe',
          method: 'POST',
          body: {
            'clip_id': 'demo-recording-clip',
            'data_origin': 'user',
            'upload_confirmed': true,
          },
        ),
        throwsA(isA<ApiException>()),
      );
      await expectLater(
        api.object('/planning/focus', method: 'POST', body: {}),
        throwsA(isA<ApiException>()),
      );
      expect(live.calls, isEmpty);
      await api.object('/me');
      expect(live.calls, ['GET /api/v1/me']);
    },
  );

  testWidgets(
    'local demo replaces the button with text without reading or uploading audio',
    (tester) async {
      final live = FakeTransport();
      final api = ApiClient(
        transport: RecordingDemoTransport(live, sample: 'transcription-test'),
        baseUrl: 'https://app.local',
      );
      final local = FakeCapture();
      final store = RecordingTodoStore(api: api, userId: 'u', platform: local);
      await store.refresh(force: true);
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: Scaffold(
            body: RecordingTodoAttachment(
              store: store,
              taskId: 'demo-recording-task',
              timezone: 'Asia/Shanghai',
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('转写'));
      await tester.pumpAndSettle();
      expect(find.text('确认模拟转写'), findsNothing);
      expect(find.text('转写'), findsNothing);
      expect(find.text('【模拟转写】今天先完成英语复习，再整理阅读笔记。'), findsOneWidget);
      expect(local.reads, 0);
      expect(live.calls, isEmpty);
      final other = ApiClient(
        transport: RecordingDemoTransport(live, sample: 'transcription-test'),
        baseUrl: api.baseUrl,
      );
      expect(
        (await other.list('/integrations/life-capture/tasks'))
            .single['record']['transcript'],
        contains('【模拟转写】'),
      );
      await tester.pumpWidget(const SizedBox());
      store.dispose();
    },
  );
}
