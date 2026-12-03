import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/features/desktop/public.dart';
import 'package:jiawoheng_client/features/desktop/task_detail_page.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:jiawoheng_client/shared/ui/components.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'client_test.dart' as support;

TransportResponse ok(Object data) => TransportResponse(200, jsonEncode(data));

/// 信风的手机侧假传输：字段与已提交契约一致，写请求只记录不发到任何电脑。
class BridgeTransport extends support.FakeTransport {
  BridgeTransport({
    this.paired = true,
    this.online = true,
    this.requireApproval = true,
    this.state = 'running',
  }) {
    loggedIn = true;
  }

  final bool paired;
  final bool online;
  final bool requireApproval;
  String state;

  Map<String, dynamic>? assignedBody;
  String? approvedReason;
  String? deniedReason;
  String? inputText;
  String? renamedTo;
  String tasksQuery = '';
  bool cancelRequested = false;
  int detailReads = 0;

  /// 吊销后服务端不再返回这台设备（列表与统计一起消失）。
  bool revoked = false;

  Map<String, dynamic> get device => {
    'id': 'd1',
    'name': '工作站',
    'platform': 'windows',
    'connector_version': '0.3.1',
    'state': online ? 'online' : 'offline',
    'online': online,
    'agents': [
      {
        'id': 'claude',
        'label': 'Claude Code',
        'available': true,
        'version': '1.2.3',
        'capabilities': ['edit_files'],
        'models': ['sonnet'],
        'default_workdir': 'D:/work',
      },
      {
        'id': 'codex',
        'label': 'Codex',
        'available': false,
        'version': '',
        'capabilities': [],
        'models': [],
        'default_workdir': '',
      },
    ],
    'policy': {
      'max_parallel': 1,
      'timeout_minutes': 45,
      'require_approval': requireApproval,
      'workspaces': [
        {'path': 'D:/project/demo', 'label': '演示仓库', 'writable': true},
        {'path': 'D:/notes', 'label': '笔记', 'writable': false},
      ],
    },
    'last_seen_at': '2026-11-18T02:30:00Z',
    'paired_at': '2026-11-01T00:00:00Z',
  };

  Map<String, dynamic> get task => {
    'id': 't1',
    'device_id': 'd1',
    'agent': 'claude',
    'title': '修掉 CI 偶发失败',
    'prompt': '连跑三遍 CI，找出偶利用例并给出验证',
    'state': state,
    'origin': 'manual',
    'origin_ref': null,
    'workdir': 'D:/project/demo',
    'permission_mode': 'ask',
    'model_role': null,
    'seq': 3,
    'attempt': 1,
    'result_summary': state == 'succeeded' ? '已定位并修复' : '',
    'exit_code': null,
    'error_code': '',
    'session_ref': 'sess-9',
    'created_at': '2026-11-18T02:00:00Z',
    'assigned_at': '2026-11-18T02:00:01Z',
    'started_at': '2026-11-18T02:00:02Z',
    'finished_at': null,
    'cancel_requested_at': null,
    'lease_expires_at': '2026-11-18T02:02:02Z',
  };

  /// 详情每页只带这一批事件，cursor>0 表示已读到尾部。
  List<Map<String, dynamic>> events(int cursor) => cursor > 0
      ? const []
      : [
          {
            'id': 1,
            'seq': 1,
            'kind': 'message',
            'payload': {'text': '我先看看 CI 的失败日志'},
            'created_at': '2026-11-18T02:00:10Z',
          },
          {
            'id': 2,
            'seq': 2,
            'kind': 'tool_call',
            'payload': {'name': 'bash', 'input': 'gh run list'},
            'created_at': '2026-11-18T02:00:12Z',
          },
          {
            'id': 3,
            'seq': 3,
            'kind': 'usage',
            'payload': {
              'input_tokens': 1200,
              'output_tokens': 340,
              'model': 'sonnet',
            },
            'created_at': '2026-11-18T02:00:20Z',
          },
        ];

  String route(Uri uri) {
    final index = uri.path.indexOf('/bridge/');
    return index < 0 ? uri.path : uri.path.substring(index);
  }

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    final path = route(uri);
    if (!path.startsWith('/bridge/')) return super.send(method, uri, body);
    calls.add('$method ${uri.path}');
    if (path == '/bridge/status') {
      return ok({
        'devices': paired && !revoked ? 1 : 0,
        'online_devices': paired && online && !revoked ? 1 : 0,
        'active_tasks': state == 'running' ? 1 : 0,
        'protocol_version': 1,
      });
    }
    if (path == '/bridge/devices') {
      return ok(paired && !revoked ? [device] : []);
    }
    if (path.startsWith('/bridge/devices/')) {
      if (method == 'DELETE') {
        revoked = true;
        return const TransportResponse(204, '');
      }
      renamedTo = (body! as Map)['name'] as String;
      return ok({...device, 'name': renamedTo});
    }
    if (path == '/bridge/tasks') {
      if (method == 'POST') {
        assignedBody = Map<String, dynamic>.from(body! as Map);
        state = 'queued';
        return ok(task);
      }
      tasksQuery = uri.query;
      final active = uri.queryParameters['state'] == 'active';
      if (!paired || (active && state == 'succeeded')) return ok([]);
      return ok([task]);
    }
    if (path == '/bridge/tasks/t1/approve') {
      approvedReason = (body! as Map)['reason'] as String;
      state = 'running';
      return ok(task);
    }
    if (path == '/bridge/tasks/t1/deny') {
      deniedReason = (body! as Map)['reason'] as String;
      state = 'cancelled';
      return ok(task);
    }
    if (path == '/bridge/tasks/t1/cancel') {
      cancelRequested = true;
      state = 'cancelled';
      return ok(task);
    }
    if (path == '/bridge/tasks/t1/input') {
      inputText = (body! as Map)['text'] as String;
      return ok({...events(0).first, 'kind': 'answer'});
    }
    if (path.startsWith('/bridge/tasks/')) {
      detailReads += 1;
      final cursor = int.tryParse(uri.queryParameters['cursor'] ?? '0') ?? 0;
      return ok({
        'task': task,
        'events': events(cursor),
        'artifacts': [
          {
            'id': 'a1',
            'kind': 'diff',
            'name': 'patch.diff',
            'path': r'~\runs\t1\patch.diff',
            'mime': 'text/plain',
            'size': 128,
            'sha256': 'deadbeef',
            'text': '- retry: 3\n+ retry: 1',
            'truncated': false,
            'created_at': '2026-11-18T02:00:30Z',
          },
        ],
        'links': [
          {'kind': 'todo', 'ref_id': 'task-9'},
        ],
        'next_cursor': 3,
      });
    }
    return ok([]);
  }
}

/// 竖屏手机尺寸：指派弹层与设备卡片要按真实高度排版才看得出问题。
void phoneSurface(WidgetTester tester) {
  tester.view.physicalSize = const Size(430, 1200);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> pumpBridge(WidgetTester tester, Widget child) => tester.pumpWidget(
  MaterialApp(
    theme: appTheme(),
    locale: const Locale('zh', 'CN'),
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    home: child,
  ),
);

ApiClient bridgeClient(BridgeTransport transport) =>
    ApiClient(transport: transport, baseUrl: 'http://localhost');

Future<void> teardown(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox.shrink());
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets('「我的」里的桌面入口显示真实状态并能打开桌面页', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport();
    await tester.pumpWidget(JiawohengApp(api: bridgeClient(transport)));
    await tester.pumpAndSettle();
    await tester.tap(
      find.descendant(
        of: find.byType(NavigationBar),
        matching: find.text('我的'),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.descendant(
        of: find.widgetWithText(PageTabs, '设置'),
        matching: find.text('设置'),
      ),
    );
    await tester.pumpAndSettle();
    final entry = find.text('桌面 Agent');
    await tester.ensureVisible(entry);
    await tester.pumpAndSettle();
    expect(find.text('1/1 台电脑在线 · 1 个任务进行中'), findsOneWidget);
    await tester.tap(entry);
    await tester.pumpAndSettle();
    expect(find.text('任务工作台'), findsOneWidget);
    expect(find.text('claude · 工作站 · 手动指派'), findsOneWidget);
    await teardown(tester);
  });

  testWidgets('工作台优先任务，设备策略在设备分页查看', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport();
    await pumpBridge(
      tester,
      DesktopPage(api: bridgeClient(transport), timezone: 'Asia/Shanghai'),
    );
    await tester.pumpAndSettle();
    expect(find.text('claude · 工作站 · 手动指派'), findsOneWidget);
    expect(find.text('执行中'), findsOneWidget);
    expect(transport.tasksQuery, 'limit=30&offset=0');
    await tester.tap(find.text('进行中').last);
    await tester.pumpAndSettle();
    expect(transport.tasksQuery, 'state=active&limit=30&offset=0');
    await tester.tap(find.text('设备').last);
    await tester.pumpAndSettle();
    expect(find.text('windows · 信风 0.3.1 · 最近在线 10:30'), findsOneWidget);
    expect(find.text('Claude Code 1.2.3'), findsOneWidget);
    expect(find.text('Codex 未安装'), findsOneWidget);
    expect(find.text('并发 1 · 超时 45 分钟 · 执行前审批 · 开放 2 个目录'), findsOneWidget);
    await teardown(tester);
  });

  testWidgets('离线设备没有指派入口，未配对时指引到电脑端登录', (tester) async {
    phoneSurface(tester);
    final offline = BridgeTransport(online: false, state: 'succeeded');
    await pumpBridge(
      tester,
      DesktopPage(api: bridgeClient(offline), timezone: 'Asia/Shanghai'),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('设备').last);
    await tester.pumpAndSettle();
    expect(find.text('离线'), findsOneWidget);
    expect(find.byTooltip('指派任务'), findsNothing);
    expect(
      tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, '指派任务'))
          .onPressed,
      isNull,
    );
    expect(find.text('修掉 CI 偶发失败'), findsNothing); // 设备分页不混入任务列表
    await teardown(tester);

    final none = BridgeTransport(paired: false);
    await pumpBridge(
      tester,
      DesktopPage(api: bridgeClient(none), timezone: 'Asia/Shanghai'),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('设备').last);
    await tester.pumpAndSettle();
    expect(find.text('还没有配对的电脑'), findsOneWidget);
    expect(
      find.textContaining('在电脑上打开「交我衡」并用同一个账号登录'),
      findsOneWidget,
      reason: '绑定只走电脑端登录，不再有配对码',
    );
    expect(find.text('添加设备'), findsNothing);
    expect(find.byTooltip('生成配对码'), findsNothing);
    expect(none.calls.where((call) => call.contains('pair-codes')), isEmpty);
    await teardown(tester);

    final busy = BridgeTransport(online: false);
    await pumpBridge(
      tester,
      Scaffold(
        body: Builder(
          builder: (context) => FilledButton(
            onPressed: () => assignTodoToDesktop(
              context,
              bridgeClient(busy),
              taskId: 'task-9',
              title: '整理周报',
            ),
            child: const Text('open'),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    expect(find.text('桌面不在线'), findsOneWidget);
    expect(find.text('指派给桌面 Agent'), findsNothing);
    expect(busy.assignedBody, isNull);
    await teardown(tester);
  });

  testWidgets('吊销成功后这台设备从列表与统计里消失，历史任务仍记得它的名字', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport();
    await pumpBridge(
      tester,
      DesktopPage(api: bridgeClient(transport), timezone: 'Asia/Shanghai'),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('设备').last);
    await tester.pumpAndSettle();
    expect(find.text('工作站'), findsOneWidget);
    expect(find.text('windows · 信风 0.3.1 · 最近在线 10:30'), findsOneWidget);

    await tester.tap(find.text('吊销'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认吊销'));
    await tester.pumpAndSettle();

    expect(
      transport.calls,
      contains('DELETE /api/v1/bridge/devices/d1'),
      reason: '确认后必须真的发吊销请求',
    );
    expect(find.text('已吊销 工作站'), findsOneWidget);
    expect(
      find.text('windows · 信风 0.3.1 · 最近在线 10:30'),
      findsNothing,
      reason: '吊销后不该残留一行点不动的「已吊销」卡片',
    );
    expect(find.text('还没有配对的电脑'), findsOneWidget);
    await tester.tap(find.text('全部任务'));
    await tester.pumpAndSettle();
    expect(
      find.text('claude · 工作站 · 手动指派'),
      findsOneWidget,
      reason: '设备消失后，历史任务仍要用记住的名字',
    );
    await teardown(tester);
  });

  testWidgets('待办指派只给白名单目录，缺字段不发请求，来源要带幂等键', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport();
    await pumpBridge(
      tester,
      Scaffold(
        body: Builder(
          builder: (context) => FilledButton(
            onPressed: () => assignTodoToDesktop(
              context,
              bridgeClient(transport),
              taskId: 'task-9',
              title: '整理周报',
            ),
            child: const Text('open'),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();

    expect(find.text('来自待办 · 工作站'), findsOneWidget);
    expect(find.text('这台电脑报告了 2 个 Agent，1 个当前不可用。'), findsOneWidget);
    expect(find.text('Claude Code 1.2.3'), findsOneWidget);
    expect(find.text('新建独立任务目录'), findsOneWidget);
    expect(tester.widget<Switch>(find.byType(Switch)).onChanged, isNull);

    await tester.tap(find.byType(DropdownButtonFormField<String>).last);
    await tester.pumpAndSettle();
    expect(find.text('笔记（只读）'), findsOneWidget);
    await tester.tap(find.text('笔记（只读）'));
    await tester.pumpAndSettle();

    await tester.enterText(find.widgetWithText(TextField, '任务标题'), '');
    await tester.tap(find.widgetWithText(FilledButton, '确认并派单'));
    await tester.pumpAndSettle();
    expect(find.text('请补充任务标题和具体要求'), findsOneWidget);
    expect(transport.assignedBody, isNull);

    await tester.enterText(find.widgetWithText(TextField, '任务标题'), '整理周报');
    await tester.tap(find.widgetWithText(FilledButton, '确认并派单'));
    await tester.pumpAndSettle();

    final body = transport.assignedBody!;
    expect(body['device_id'], 'd1');
    expect(body['agent'], 'claude');
    expect(body['title'], '整理周报');
    expect(body['prompt'], startsWith('来自交我衡待办：整理周报'));
    expect(body['workdir'], 'D:/notes');
    expect(body['permission_mode'], 'ask');
    expect(body['origin'], 'todo');
    expect(body['origin_ref'], 'task-9');
    expect(body['idempotency_key'], startsWith('dispatch-'));
    expect(find.text('整理周报'), findsNothing);
    await teardown(tester);
  });

  testWidgets('详情页分页读满事件，批准后把决定推给桌面', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport(state: 'awaiting_approval');
    await pumpBridge(
      tester,
      TaskDetailPage(
        api: bridgeClient(transport),
        taskId: 't1',
        title: '修掉 CI 偶发失败',
        timezone: 'Asia/Shanghai',
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('等待审批'), findsOneWidget);
    expect(find.text('Agent 在等你审批'), findsOneWidget);
    expect(find.text('目录 D:/project/demo'), findsOneWidget);
    expect(find.text('执行前需审批'), findsOneWidget);
    expect(find.text('会话 sess-9'), findsNothing);
    expect(find.text('我先看看 CI 的失败日志'), findsOneWidget);
    await tester.tap(find.text('执行记录'));
    await tester.pumpAndSettle();
    expect(find.text('调用工具'), findsOneWidget);
    expect(find.text('输入 1200 · 输出 340 · sonnet'), findsOneWidget);
    await tester.tap(find.text('交付物'));
    await tester.pumpAndSettle();
    expect(find.text('patch.diff · diff'), findsOneWidget);
    expect(transport.detailReads, greaterThanOrEqualTo(2));
    await tester.tap(find.text('概览'));
    await tester.pumpAndSettle();

    await tester.tap(find.widgetWithText(FilledButton, '批准'));
    await tester.pumpAndSettle();
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(FilledButton, '批准'),
      ),
    );
    await tester.pumpAndSettle();

    expect(transport.approvedReason, '');
    expect(transport.calls, contains('POST /api/v1/bridge/tasks/t1/approve'));
    expect(
      find.text(
        '决定会推给桌面，最终是否执行由那台机器判定；在电脑上执行 bridge approve / bridge deny 同样有效，谁先表态算谁。',
      ),
      findsNothing,
    );
    expect(find.text('执行中'), findsOneWidget);
    await teardown(tester);
  });

  testWidgets('运行中可以追加指令，也可以请求取消', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport();
    await pumpBridge(
      tester,
      TaskDetailPage(
        api: bridgeClient(transport),
        taskId: 't1',
        title: '修掉 CI 偶发失败',
        timezone: 'Asia/Shanghai',
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('等待审批'), findsNothing);

    await tester.enterText(find.byType(TextField), '先只改测试，别动业务代码');
    await tester.tap(find.byTooltip('发送'));
    await tester.pumpAndSettle();
    expect(transport.inputText, '先只改测试，别动业务代码');
    expect(transport.calls, contains('POST /api/v1/bridge/tasks/t1/input'));

    await tester.tap(find.widgetWithText(OutlinedButton, '取消'));
    await tester.pumpAndSettle();
    expect(transport.cancelRequested, isTrue);
    expect(find.text('已取消'), findsOneWidget);
    expect(find.byTooltip('发送'), findsNothing);
    await teardown(tester);
  });

  testWidgets('桌面拒绝审批时手机显示服务端原因，不假装已结束', (tester) async {
    phoneSurface(tester);
    final transport = BridgeTransport(state: 'awaiting_approval');
    await pumpBridge(
      tester,
      TaskDetailPage(
        api: bridgeClient(transport),
        taskId: 't1',
        title: '修掉 CI 偶发失败',
        timezone: 'Asia/Shanghai',
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.widgetWithText(OutlinedButton, '拒绝'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextField),
      ),
      '这个改动我自己在桌面做',
    );
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(FilledButton, '拒绝'),
      ),
    );
    await tester.pumpAndSettle();

    expect(transport.deniedReason, '这个改动我自己在桌面做');
    expect(find.text('已取消'), findsOneWidget);
    await teardown(tester);
  });
}
