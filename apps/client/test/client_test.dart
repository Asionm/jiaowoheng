import 'dart:convert';
import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/features/agent/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

class FakeTransport implements ApiTransport {
  bool loggedIn = false, cleared = false;
  final calls = <String>[];
  final tasks = <Map<String, dynamic>>[];
  final messages = <Map<String, dynamic>>[];
  Future<TransportResponse> Function(String, Uri, Object?)? handler;
  Map<String, dynamic> profile = {
    'id': 'u',
    'username': 'user',
    'display_name': '同学',
    'timezone': 'Asia/Shanghai',
    'preferences': Preferences.fromJson({}).toJson(),
  };
  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      const Stream.empty();
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    calls.add('$method ${uri.path}');
    if (handler != null) return handler!(method, uri, body);
    dynamic data = [];
    if (uri.path.endsWith('/session') && method == 'POST') {
      loggedIn = true;
      data = {'user': profile};
    } else if (uri.path.endsWith('/session') && method == 'DELETE') {
      loggedIn = false;
      data = {'ok': true};
    } else if (!loggedIn) {
      return const TransportResponse(401, '{"error":{"message":"请先登录"}}');
    } else if (uri.path.endsWith('/me')) {
      data = profile;
    } else if (uri.path.endsWith('/messages')) {
      if (method == 'POST') {
        messages.add({
          'id': 'm',
          'role': 'user',
          'content': (body as Map)['content'],
          'created_at': '2026-11-17T00:00:00Z',
        });
      }
      data = messages;
    } else if (uri.path.endsWith('/tasks')) {
      if (method == 'POST') {
        final task = {
          'id': 't',
          'title': (body as Map)['title'],
          'due_at': null,
          'estimated_minutes': null,
          'status': 'pending',
          'important': false,
          'version': 1,
          'created_at': '2026-11-17T00:00:00Z',
        };
        tasks.add(task);
        data = task;
      } else {
        data = tasks;
      }
    } else if (uri.path.endsWith('/overview')) {
      data = {
        'date': '2026-11-17',
        'timezone': 'Asia/Shanghai',
        'days': [
          {
            'date': '2026-11-17',
            'health': 0,
            'planning': tasks.length,
            'other': 0,
          },
        ],
        'total': tasks.length,
        'health': 0,
        'planning': tasks.length,
        'completed': 0,
        'day_total': tasks.length,
        'day_health': 0,
        'day_planning': tasks.length,
        'day_completed': 0,
        'timeline': [],
        'summary': '记录来自服务器',
        'day_summary': '记录来自服务器',
      };
    } else if (uri.path.endsWith('/week')) {
      data = {
        'week_start': '2026-11-16',
        'week_end': '2026-11-22',
        'timezone': 'Asia/Shanghai',
        'days': [
          for (var i = 0; i < 7; i++)
            {
              'date': '2026-11-${16 + i}',
              'health': 0,
              'planning': 0,
              'other': 0,
            },
        ],
        'total': 0,
        'health': 0,
        'planning': 0,
        'other': 0,
        'completed': 0,
        'tasks_completed': 0,
        'focus_minutes': 0,
        'active_days': 0,
        'top_day': '',
        'timeline': [],
        'summary': '这一周还没有留下生活记录。',
      };
    }
    return TransportResponse(200, jsonEncode(data));
  }

  @override
  Future<void> clear() async {
    cleared = true;
  }

  @override
  void close() {}
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  testWidgets('empty planning opens inspiration from its shortcut', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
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
    await tester.tap(find.text('计划').last);
    await tester.pumpAndSettle();
    expect(find.text('计划清空了，找点灵感吧'), findsOneWidget);
    await tester.ensureVisible(find.text('去找灵感'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('去找灵感'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(AppBar, '灵感'), findsOneWidget);
    expect(transport.calls, contains('GET /api/v1/agent/recommendations'));
    expect(tester.takeException(), isNull);
  });

  test(
    'expired session clears credentials and notifies once per request',
    () async {
      final transport = FakeTransport();
      final api = ApiClient(transport: transport, baseUrl: 'http://localhost');
      var expired = 0;
      api.onUnauthorized = () => expired++;
      await expectLater(api.request('/me'), throwsA(isA<ApiException>()));
      expect(transport.cleared, isTrue);
      expect(expired, 1);
      expect(Preferences.fromJson({}).agent_planning_access, isFalse);
      expect(
        Profile.fromJson(transport.profile).preferences.health_visible,
        isTrue,
      );
    },
  );
  test('API errors preserve the server message and malformed responses are explained', () async {
    final transport = FakeTransport()
      ..handler = (_, _, _) async =>
          const TransportResponse(403, '{"error":{"message":"请求来源不受信任"}}');
    final api = ApiClient(transport: transport, baseUrl: 'http://localhost');
    await expectLater(
      api.request('/tasks'),
      throwsA(
        isA<ApiException>().having((e) => e.message, 'message', '请求来源不受信任'),
      ),
    );
    transport.handler = (_, _, _) async =>
        const TransportResponse(502, '<html>Bad Gateway</html>');
    await expectLater(
      api.request('/tasks'),
      throwsA(
        isA<ApiException>().having(
          (e) => e.message,
          'message',
          contains('服务器响应异常'),
        ),
      ),
    );
  });
  testWidgets('phone login, task creation, global chat and keyboard layout', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final transport = FakeTransport();
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('进入交我衡'), findsOneWidget);
    await tester.enterText(
      find.widgetWithText(TextFormField, '账号'),
      'jiaowoheng',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, '密码'),
      'password',
    );
    await tester.ensureVisible(find.text('进入交我衡'));
    await tester.tap(find.text('进入交我衡'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
    await tester.tap(find.text('计划').last);
    await tester.pumpAndSettle();
    final addFinder = find.text('添加待办');
    for (var i = 0; i < 12 && addFinder.evaluate().isEmpty; i++) {
      await tester.fling(
        find.byType(ListView).first,
        const Offset(0, -600),
        2000,
      );
      await tester.pump(const Duration(milliseconds: 400));
    }
    await tester.pumpAndSettle();
    expect(addFinder, findsOneWidget);
    await tester.tap(addFinder);
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, '待办名称'), '读一章书');
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, '添加待办').last);
    await tester.pumpAndSettle();
    expect(transport.tasks.single['title'], '读一章书');
    await tester.enterText(
      find.widgetWithText(TextField, '例如：帮我回顾最近的记录…'),
      '回顾最近的记录',
    );
    await tester.pump();
    await tester.tap(find.byTooltip('发送消息'));
    await tester.pumpAndSettle();
    expect(transport.messages.single['content'], '回顾最近的记录');
    tester.view.physicalSize = const Size(320, 700);
    tester.view.viewInsets = const FakeViewPadding(bottom: 270);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    tester.view.resetViewInsets();
    await tester.pumpAndSettle();
    await tester.tap(find.text('我的').last);
    await tester.pumpAndSettle();
    expect(find.text('记录来自服务器'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'navigation preserves health and settings drafts and refreshes records',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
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
      await tester.tap(find.text('健康').last);
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('记一餐'),
        150,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.tap(find.text('记一餐'));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.byKey(const Key('meal-items')),
        120,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.enterText(find.byKey(const Key('meal-items')), '米饭、青菜');
      await tester.tap(find.text('计划').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('健康').last);
      await tester.pumpAndSettle();
      expect(find.text('米饭、青菜'), findsOneWidget);
      expect(
        transport.calls.where((v) => v.endsWith('/health/meals')).length,
        2,
      );
      await tester.tap(find.text('我的').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('设置'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, '昵称'), '未保存的昵称');
      await tester.tap(find.text('计划').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('我的').last);
      await tester.pumpAndSettle();
      expect(find.text('未保存的昵称'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'four pages fit narrow screens, keyboard, large text and desktop',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetViewInsets);
      final transport = FakeTransport()..loggedIn = true;
      await tester.pumpWidget(
        JiawohengApp(
          api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        ),
      );
      for (final width in [320.0, 390.0, 768.0, 1440.0]) {
        tester.view.physicalSize = Size(width, 844);
        await tester.pumpAndSettle();
        for (final label in ['Agent', '健康', '计划', '我的']) {
          await tester.tap(find.text(label).last);
          await tester.pumpAndSettle();
          expect(
            find.byType(NavigationRail),
            width >= 1000 ? findsOneWidget : findsNothing,
          );
          expect(tester.takeException(), isNull, reason: '$width / $label');
        }
      }
      tester.view.physicalSize = const Size(320, 700);
      tester.view.viewInsets = const FakeViewPadding(bottom: 270);
      await tester.pumpAndSettle();
      expect(find.byType(NavigationBar), findsNothing);
      expect(find.byTooltip('发送消息'), findsOneWidget);
      expect(tester.takeException(), isNull);
      tester.view.resetViewInsets();
      tester.platformDispatcher.textScaleFactorTestValue = 1.5;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await tester.pumpAndSettle();
      for (final label in ['Agent', '健康', '计划', '我的']) {
        await tester.tap(find.text(label).last);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull, reason: 'large text / $label');
      }
    },
  );

  testWidgets(
    'agent preserves a new draft during reply and reuses request ID on retry',
    (tester) async {
      final response = Completer<TransportResponse>();
      final sent = <Map>[];
      final transport = FakeTransport()
        ..handler = (method, uri, body) async {
          sent.add(body as Map);
          return response.future;
        };
      final controller = AgentController(
        ApiClient(transport: transport, baseUrl: 'http://localhost'),
      )..loading = false;
      addTearDown(controller.dispose);
      controller.draft.text = '第一条';
      final pending = controller.send();
      await controller.send();
      // 流式通道（Fake 返回空流）→ 零事件 → 回退一次性请求，需要几个微任务。
      await tester.pump();
      expect(sent, hasLength(1));
      expect(controller.pendingText, '第一条');
      controller.draft.text = '下一条草稿';
      response.complete(const TransportResponse(200, '[]'));
      await pending;
      expect(controller.draft.text, '下一条草稿');
      var failed = false;
      transport.handler = (method, uri, body) async {
        sent.add(body as Map);
        if (!failed) {
          failed = true;
          return const TransportResponse(503, '{"error":{"message":"稍后重试"}}');
        }
        return const TransportResponse(200, '[]');
      };
      await controller.send();
      expect(controller.draft.text, '下一条草稿');
      expect(controller.error, isNotNull);
      await controller.send();
      expect(sent[1]['request_id'], sent[2]['request_id']);
      expect(controller.draft.text, isEmpty);
      expect(controller.error, isNull);
      await tester.pump();
    },
  );

  testWidgets('todo rows keep the check circle and star visible at rest', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final transport = FakeTransport()
      ..tasks.add({
        'id': 't1',
        'title': '开会',
        'due_at': null,
        'estimated_minutes': null,
        'status': 'pending',
        'important': false,
        'version': 1,
        'created_at': '2026-11-17T00:00:00Z',
      });
    await tester.pumpWidget(
      JiawohengApp(
        api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextFormField, '账号'),
      'jiaowoheng',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, '密码'),
      'password',
    );
    await tester.tap(find.text('进入交我衡'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('计划').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('全部待办'));
    await tester.pumpAndSettle();

    final circle = find.byWidgetPredicate(
      (widget) =>
          widget is AnimatedContainer &&
          widget.decoration is BoxDecoration &&
          (widget.decoration as BoxDecoration).shape == BoxShape.circle,
    );
    expect(circle, findsOneWidget);
    // 弹性缩放静止时必须是 1，缩到 0 会让圆圈和星标一起消失。
    expect(tester.getRect(circle).size, const Size(22, 22));
    expect(
      tester.getRect(find.byIcon(Icons.star_outline_rounded)).size,
      const Size(22, 22),
    );
  });
}
