import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

import 'client_test.dart' as support;

class ActionTransport extends support.FakeTransport {
  bool confirmed = false;
  final bool conflict;
  ActionTransport({this.conflict = false}) {
    loggedIn = true;
    messages.addAll([
      {
        'id': 'm1',
        'role': 'user',
        'content': '开始15分钟专注',
        'sequence': 1,
        'created_at': '2026-11-18T00:00:00Z',
      },
      {
        'id': 'm2',
        'role': 'assistant',
        'content': '已拟好，确认后开始。',
        'sequence': 2,
        'created_at': '2026-11-18T00:00:01Z',
      },
    ]);
  }

  Map<String, dynamic> get action => {
    'id': 'focus-action',
    'title': '开始专注',
    'tool': 'start_focus',
    'arguments': {'minutes': 15},
    'evidence': {},
    'status': confirmed ? 'executed' : 'pending',
    'version': 1,
    'expires_at': '2099-01-01T00:00:00Z',
    'source_message_id': 'm1',
    'result': confirmed
        ? {
            'client_action': 'start_focus',
            'minutes': 15,
            'task_label': '自由专注',
            'task_id': null,
          }
        : null,
  };
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/agent/actions')) {
      return TransportResponse(200, jsonEncode(confirmed ? [] : [action]));
    }
    if (uri.path.endsWith('/agent/briefing')) {
      return const TransportResponse(200, 'null');
    }
    if (uri.path.endsWith('/confirm')) {
      if (conflict) {
        return const TransportResponse(
          409,
          '{"error":{"message":"操作已变化，请刷新"}}',
        );
      }
      confirmed = true;
      return TransportResponse(200, jsonEncode(action));
    }
    return super.send(method, uri, body);
  }
}

class DiaryTransport extends support.FakeTransport {
  String? requestedDay;
  DiaryTransport() {
    loggedIn = true;
  }
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/agent/actions')) {
      return const TransportResponse(200, '[]');
    }
    if (uri.path.endsWith('/agent/briefing')) {
      return TransportResponse(
        200,
        jsonEncode({
          'id': 'report-1',
          'kind': 'report',
          'title': '上周留下的小进展',
          'body': '完成生物复习，也记下了当时的心情。',
          'page': 'journal',
          'day': '2026-11-15',
          'report_type': 'natural_week',
        }),
      );
    }
    if (uri.path.endsWith('/journal/reports')) {
      requestedDay = uri.queryParameters['day'];
      return TransportResponse(
        200,
        jsonEncode([
          {
            'id': 'report-1',
            'report_type': 'natural_week',
            'period_start': '2026-11-09',
            'period_end': '2026-11-15',
            'timezone': 'Asia/Shanghai',
            'generated_at': '2026-11-16T01:00:00Z',
            'content': {
              'method': 'model_diary_v1',
              'headline': '小进展的一周',
              'diary': '你完成了生物复习，记录说整理完笔记后心情轻松。',
            },
          },
        ]),
      );
    }
    return super.send(method, uri, body);
  }
}

class HistoryTransport extends support.FakeTransport {
  HistoryTransport() {
    loggedIn = true;
    messages.addAll([
      {
        'id': 'm1',
        'role': 'user',
        'content': '打开番茄钟计时25分钟',
        'sequence': 1,
        'created_at': '2026-11-18T00:00:00Z',
      },
      {
        'id': 'm2',
        'role': 'assistant',
        'content': '专注已结束，记下了 25 分钟。',
        'sequence': 2,
        'created_at': '2026-11-18T00:25:00Z',
      },
    ]);
  }
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/agent/actions')) {
      return const TransportResponse(200, '[]');
    }
    if (uri.path.endsWith('/agent/briefing')) {
      return const TransportResponse(200, 'null');
    }
    return super.send(method, uri, body);
  }
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  testWidgets(
    'confirming an Agent card opens the real focus screen without a completion record',
    (tester) async {
      final transport = ActionTransport();
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      await tester.pumpAndSettle();
      final confirm = find.widgetWithText(FilledButton, '开始专注');
      await tester.ensureVisible(confirm);
      await tester.tap(confirm);
      await tester.pumpAndSettle();
      expect(transport.confirmed, isTrue);
      expect(find.text('15:00'), findsOneWidget);
      expect(find.text('背景声'), findsOneWidget);
      expect(
        transport.calls.where((c) => c == 'POST /api/v1/planning/focus'),
        isEmpty,
      );
      await tester.tap(find.widgetWithText(OutlinedButton, '放弃'));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'a stale action remains visible with an error and is not treated as executed',
    (tester) async {
      final transport = ActionTransport(conflict: true);
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      await tester.pumpAndSettle();
      final confirm = find.widgetWithText(FilledButton, '开始专注');
      await tester.ensureVisible(confirm);
      await tester.tap(confirm);
      await tester.pumpAndSettle();
      expect(transport.confirmed, isFalse);
      expect(find.text('操作已变化，请刷新'), findsOneWidget);
      expect(find.text('15:00'), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'a reload shows the welcome panel with the pending card in the first screen',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = ActionTransport();
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      await tester.pumpAndSettle();
      // 刷新后的首屏是欢迎面板，不是上一轮的聊天记录。
      expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
      expect(find.text('已拟好，确认后开始。'), findsNothing);
      // 待确认卡片必须在面板里，而不是被面板挤到看不见的地方。
      final confirm = find.widgetWithText(FilledButton, '开始专注');
      expect(confirm, findsOneWidget);
      expect(tester.getRect(confirm).bottom, lessThanOrEqualTo(844));
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'a finished conversation reloads into the welcome panel, with history one tap away',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = HistoryTransport();
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('专注已结束，记下了 25 分钟。'), findsNothing);
      expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
      // 历史没有丢：面板底部就有回到聊天的入口，顶部的「开始新一轮」也随时可用。
      final historyEntry = find.text('查看聊天记录');
      await tester.dragUntilVisible(
        historyEntry,
        find.byType(ListView).first,
        const Offset(0, -120),
      );
      await tester.tap(historyEntry);
      await tester.pumpAndSettle();
      expect(find.text('专注已结束，记下了 25 分钟。'), findsOneWidget);
      expect(find.byKey(const ValueKey('agent-welcome')), findsNothing);
      await tester.tap(find.byIcon(Icons.add_comment_outlined));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'reloading the app hands a running focus session back to the timer',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = ActionTransport();
      ApiClient api() =>
          ApiClient(transport: transport, baseUrl: 'http://localhost');
      await tester.pumpWidget(JiawohengApp(api: api()));
      await tester.pumpAndSettle();
      final confirm = find.widgetWithText(FilledButton, '开始专注');
      await tester.ensureVisible(confirm);
      await tester.tap(confirm);
      await tester.pumpAndSettle();
      expect(find.text('15:00'), findsOneWidget);
      // 刷新：应用整个重建，只剩存储里那条还在跑的记录。
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(JiawohengApp(api: api()));
      await tester.pumpAndSettle();
      expect(find.text('正在专注'), findsOneWidget);
      // 恢复按真实墙上时间计时，测试执行耗时也应扣除。
      expect(
        find.textContaining(RegExp(r'^(15:00|14:[0-5]\d)$')),
        findsOneWidget,
      );
      // 放弃之后记录清掉，再刷新不该把已经结束的专注开回来。
      await tester.tap(find.widgetWithText(OutlinedButton, '放弃'));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpWidget(JiawohengApp(api: api()));
      await tester.pumpAndSettle();
      expect(find.text('正在专注'), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('a report briefing opens its own week and shows the diary once', (
    tester,
  ) async {
    final transport = DiaryTransport();
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('去看看'));
    await tester.pumpAndSettle();
    expect(transport.requestedDay, '2026-11-15');
    await tester.scrollUntilVisible(
      find.text('你完成了生物复习，记录说整理完笔记后心情轻松。'),
      120,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('你完成了生物复习，记录说整理完笔记后心情轻松。'), findsOneWidget);
    expect(find.text('生成 / 更新这周的周记'), findsOneWidget);
    expect(
      transport.calls.where((c) => c == 'POST /api/v1/journal/reports'),
      isEmpty,
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
