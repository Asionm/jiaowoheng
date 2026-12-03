import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/features/agent/public.dart';
import 'package:jiawoheng_client/features/desktop/task_detail_page.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'desktop_bridge_test.dart' as support;

class WorkspaceTransport extends support.BridgeTransport {
  WorkspaceTransport() : super(state: 'succeeded');
  bool accepted = false;
  Map<String, dynamic>? acceptance;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/tasks/t1/accept')) {
      acceptance = Map<String, dynamic>.from(body as Map);
      accepted = true;
      return support.ok([]);
    }
    final response = await super.send(method, uri, body);
    if (uri.path.endsWith('/bridge/tasks/t1')) {
      final detail = jsonDecode(response.body) as Map<String, dynamic>;
      detail['todos'] = [
        {
          'id': 'todo-1',
          'title': '交付 CI 修复',
          'status': accepted ? 'completed' : 'pending',
          'version': accepted ? 2 : 1,
          'accepted': accepted,
        },
      ];
      return support.ok(detail);
    }
    return response;
  }
}

class DispatchTransport extends WorkspaceTransport {
  bool dispatched = false;
  Map<String, dynamic> get action => {
    'id': 'dispatch-action',
    'title': '指派桌面任务',
    'tool': 'desktop_assign',
    'arguments': {
      'device_id': 'd1',
      'agent': 'claude',
      'title': '整理报告',
      'prompt': '整理一份可交付的报告',
    },
    'evidence': {'device_name': '工作站'},
    'status': dispatched ? 'executed' : 'pending',
    'version': 1,
    'expires_at': '2099-01-01T00:00:00Z',
    'source_message_id': 'dispatch-user',
    'result': dispatched ? {'id': 't1', 'state': 'queued'} : null,
  };
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/agent/actions/dispatch-action/confirm')) {
      dispatched = true;
      return support.ok(action);
    }
    if (uri.path.endsWith('/agent/actions')) {
      return support.ok(dispatched ? [] : [action]);
    }
    if (uri.path.endsWith('/agent/messages')) {
      return support.ok([
        {
          'id': 'dispatch-user',
          'role': 'user',
          'content': '帮我整理报告',
          'sequence': 1,
          'created_at': '2026-11-19T00:00:00Z',
          'actions': [action],
        },
        {
          'id': 'dispatch-reply',
          'role': 'assistant',
          'content': '桌面任务已整理好。',
          'sequence': 2,
          'parent_message_id': 'dispatch-user',
          'created_at': '2026-11-19T00:00:01Z',
        },
      ]);
    }
    return super.send(method, uri, body);
  }
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets(
    'dispatch stays in chat and lets the user choose whether to watch results',
    (tester) async {
      support.phoneSurface(tester);
      final transport = DispatchTransport();
      final controller = AgentController(support.bridgeClient(transport));
      await controller.load();
      final navigation = <Map<String, dynamic>>[];
      controller.onClientAction = (action) async {
        navigation.add(action);
      };
      await support.pumpBridge(
        tester,
        Scaffold(
          body: AgentPage(controller: controller, navigate: (_) {}),
        ),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.widgetWithText(FilledButton, '交给电脑'));
      await tester.tap(find.widgetWithText(FilledButton, '交给电脑'));
      await tester.pumpAndSettle();
      expect(transport.dispatched, isTrue);
      expect(navigation, isEmpty);
      expect(find.text('等待执行结果'), findsOneWidget);
      await tester.ensureVisible(find.text('继续工作'));
      await tester.tap(find.text('继续工作'));
      await tester.pumpAndSettle();
      expect(navigation, isEmpty);
      await tester.tap(find.text('查看进度'));
      await tester.pumpAndSettle();
      expect(navigation.single['task_id'], 't1');
      await support.teardown(tester);
      controller.dispose();
    },
  );

  testWidgets(
    'report is first; accepting requires confirmation and preserves evidence tabs',
    (tester) async {
      support.phoneSurface(tester);
      final transport = WorkspaceTransport();
      await support.pumpBridge(
        tester,
        TaskDetailPage(
          api: support.bridgeClient(transport),
          taskId: 't1',
          title: '',
          timezone: 'Asia/Shanghai',
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('执行报告'), findsOneWidget);
      expect(find.text('调用工具'), findsNothing);
      expect(transport.acceptance, isNull);
      final accept = find.text('验收并完成待办');
      await tester.ensureVisible(accept);
      await tester.tap(accept);
      await tester.pumpAndSettle();
      expect(transport.acceptance, isNull);
      await tester.tap(find.text('确认验收'));
      await tester.pumpAndSettle();
      expect(transport.acceptance, {'todo_id': 'todo-1', 'version': 1});
      expect(find.text('已验收本次执行 · 待办已完成'), findsOneWidget);
      await tester.ensureVisible(find.text('交付物'));
      await tester.tap(find.text('交付物'));
      await tester.pumpAndSettle();
      expect(find.text('patch.diff · diff'), findsOneWidget);
      await tester.tap(find.text('对话'));
      await tester.pumpAndSettle();
      expect(find.text('这次任务的对话'), findsOneWidget);
      await support.teardown(tester);
    },
  );

  testWidgets(
    'Agent opens task workspace and brings report into the existing composer',
    (tester) async {
      support.phoneSurface(tester);
      final transport = WorkspaceTransport();
      await tester.pumpWidget(
        JiawohengApp(api: support.bridgeClient(transport)),
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, '保留我的草稿');
      await tester.tap(find.byTooltip('任务工作台'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('修掉 CI 偶发失败'));
      await tester.pumpAndSettle();
      final discuss = find.text('让交我衡解读');
      await tester.ensureVisible(discuss);
      await tester.tap(discuss);
      await tester.pumpAndSettle();
      expect(find.text('桌面报告已准备好，现有草稿已保留'), findsOneWidget);
      final field = tester.widget<TextField>(find.byType(TextField).last);
      expect(field.controller!.text, '保留我的草稿');
      await tester.tap(find.text('带入报告'));
      await tester.pumpAndSettle();
      expect(field.controller!.text, contains('任务 ID：t1'));
      expect(field.controller!.text, contains('保留我的草稿'));
      expect(transport.messages, isEmpty, reason: '由用户发送，不自动调用模型');
      await support.teardown(tester);
    },
  );

  testWidgets(
    'continuation prepares a new execution with original requirements and linked todo',
    (tester) async {
      support.phoneSurface(tester);
      final transport = WorkspaceTransport();
      await support.pumpBridge(
        tester,
        TaskDetailPage(
          api: support.bridgeClient(transport),
          taskId: 't1',
          title: '',
          timezone: 'Asia/Shanghai',
        ),
      );
      await tester.pumpAndSettle();
      final next = find.text('继续这项任务');
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      final prompt = tester.widget<TextField>(
        find.widgetWithText(TextField, '任务要求与验收方式'),
      );
      expect(prompt.controller!.text, contains('已定位并修复'));
      expect(transport.assignedBody, isNull);
      expect(find.text('新建独立任务目录'), findsOneWidget);
      tester.view.physicalSize = const Size(320, 680);
      tester.view.viewInsets = const FakeViewPadding(bottom: 280);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      tester.view.resetViewInsets();
      await support.teardown(tester);
    },
  );
}
