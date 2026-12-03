import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;
import 'package:jiawoheng_client/features/planning/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:jiawoheng_client/shared/ui/components.dart';
import 'package:jiawoheng_client/shared/ui/theme.dart';

Map<String, dynamic> task(
  String id,
  String title, {
  DateTime? due,
  bool important = false,
  String status = 'pending',
}) => {
  'id': id,
  'title': title,
  'due_at': due?.toUtc().toIso8601String(),
  'estimated_minutes': null,
  'status': status,
  'important': important,
  'list_id': null,
  'recurrence': null,
  'version': 1,
  'created_at': '2026-11-18T00:00:00Z',
  'total_steps': 0,
  'done_steps': 0,
};

class PlanningTransport implements ApiTransport {
  final tasks = <Map<String, dynamic>>[];
  final lists = <Map<String, dynamic>>[];
  final creates = <Map<String, dynamic>>[];
  bool failCreate = false;
  bool failSummary = false;

  /// 与 GET /planning/summary 同口径的四项计数：badge 用例要的是"数字会跟着
  /// 增删改走"，所以这里按本地时区的日界重算，不写死。
  Map<String, dynamic> summary() {
    final location = tz.getLocation('Asia/Shanghai');
    final now = tz.TZDateTime.now(location);
    final start = tz.TZDateTime(location, now.year, now.month, now.day);
    final dayEnd = start.add(const Duration(days: 1));
    final pending = tasks
        .where((value) => value['status'] == 'pending')
        .toList();
    int count(bool Function(Map<String, dynamic>) test) =>
        pending.where(test).length;
    DateTime? due(Map<String, dynamic> value) =>
        DateTime.tryParse(value['due_at'] as String? ?? '');
    return {
      'date': start.toString().substring(0, 10),
      'timezone': 'Asia/Shanghai',
      'open_today': count(
        (value) =>
            due(value) != null &&
            !due(value)!.isBefore(start.toUtc()) &&
            due(value)!.isBefore(dayEnd.toUtc()),
      ),
      'overdue': count(
        (value) => due(value) != null && due(value)!.isBefore(start.toUtc()),
      ),
      'important_open': count((value) => value['important'] == true),
      'unscheduled': count((value) => value['due_at'] == null),
    };
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      const Stream.empty();

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    Object result = [];
    if (uri.path.endsWith('/tasks')) {
      if (method == 'POST') {
        final values = Map<String, dynamic>.from(body as Map);
        creates.add(values);
        if (failCreate) {
          return const TransportResponse(503, '{"error":{"message":"网络暂不可用"}}');
        }
        final saved = {
          ...task('new-${creates.length}', values['title'] as String),
          ...values,
        };
        tasks.add(saved);
        result = saved;
      } else {
        final status = uri.queryParameters['status'];
        final from = DateTime.tryParse(uri.queryParameters['due_from'] ?? '');
        final to = DateTime.tryParse(uri.queryParameters['due_to'] ?? '');
        result = tasks
            .where((value) {
              if (status != null && value['status'] != status) return false;
              final due = DateTime.tryParse(value['due_at'] as String? ?? '');
              if (from != null && (due == null || due.isBefore(from))) {
                return false;
              }
              if (to != null && (due == null || !due.isBefore(to))) {
                return false;
              }
              return true;
            })
            .skip(int.parse(uri.queryParameters['offset'] ?? '0'))
            .take(int.parse(uri.queryParameters['limit'] ?? '50'))
            .toList();
      }
    } else if (uri.path.contains('/tasks/') && method == 'GET') {
      result = {
        ...tasks.firstWhere((value) => value['id'] == uri.pathSegments.last),
        'steps': [],
      };
    } else if (uri.path.contains('/tasks/') && method == 'PATCH') {
      final saved = tasks.firstWhere(
        (value) => value['id'] == uri.pathSegments.last,
      );
      final values = Map<String, dynamic>.from(body as Map);
      expect(values['version'], saved['version']);
      saved.addAll(values);
      saved['version'] = (saved['version'] as int) + 1;
      result = saved;
    } else if (uri.path.endsWith('/lists')) {
      result = lists;
    } else if (uri.path.endsWith('/summary')) {
      if (failSummary) {
        return const TransportResponse(503, '{"error":{"message":"计数暂不可用"}}');
      }
      result = summary();
    }
    return TransportResponse(200, jsonEncode(result));
  }

  @override
  Future<void> clear() async {}
  @override
  void close() {}
}

Future<void> showPlan(
  WidgetTester tester,
  PlanningTransport transport, {
  double width = 390,
  double scale = 1,
  String timezone = 'Asia/Shanghai',
}) async {
  tester.view.physicalSize = Size(width, 900);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: appTheme(),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(scale)),
        child: child!,
      ),
      home: PlanningPage(
        api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
        timezone: timezone,
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> addTask(WidgetTester tester, String title) async {
  await tester.ensureVisible(find.text('添加待办').first);
  await tester.tap(find.text('添加待办').first);
  await tester.pumpAndSettle();
  await tester.enterText(find.widgetWithText(TextField, '待办名称'), title);
  await tester.pump();
}

Future<void> saveTask(WidgetTester tester) async {
  await tester.pump();
  final save = find.widgetWithText(FilledButton, '添加待办').last;
  await tester.ensureVisible(save);
  await tester.tap(save);
  await tester.pumpAndSettle();
}

/// 计数徽标的底色：文本外面那一层 Container。
Color chipColor(WidgetTester tester, String label) =>
    (tester
                .widget<Container>(
                  find
                      .ancestor(
                        of: find.text(label),
                        matching: find.byType(Container),
                      )
                      .first,
                )
                .decoration!
            as BoxDecoration)
        .color!;

/// 计划页默认停在当天，需要看全量列表的用例先切到全部待办。
Future<void> showAll(WidgetTester tester) async {
  await tester.tap(find.text('全部待办'));
  await tester.pumpAndSettle();
}

/// 徽标挂在列表头部的日历右上角，展开新建面板、勾选完成都会把滚动位置推下去，
/// 断言前先滚回顶部，否则测的是"滚出屏幕"而不是"数字不对"。
Future<void> backToBadge(WidgetTester tester) async {
  await tester.drag(find.byType(ListView).first, const Offset(0, 3000));
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(tzdata.initializeTimeZones);

  testWidgets(
    'default list includes undated tasks and keeps add above a long list',
    (tester) async {
      final transport = PlanningTransport()
        ..tasks.addAll([for (var i = 0; i < 12; i++) task('$i', '未安排的事情 $i')]);
      await showPlan(tester, transport);
      await showAll(tester); // 默认落在当天，未排期的事情要看全部待办
      expect(find.text('未安排的事情 0'), findsOneWidget);
      expect(
        tester.getTopLeft(find.text('添加待办')).dy,
        lessThan(tester.getTopLeft(find.text('未安排的事情 0')).dy),
      );
      await addTask(tester, '只写名称也能保存');
      expect(find.text('预计时长（分钟，选填）'), findsNothing);
      expect(find.text('重复'), findsNothing);
      await saveTask(tester);
      expect(transport.creates.single, {'title': '只写名称也能保存'});
      expect(transport.tasks.last['title'], '只写名称也能保存');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'today uses the profile calendar day and important filters completed tasks too',
    (tester) async {
      final location = tz.getLocation('Asia/Shanghai');
      final now = tz.TZDateTime.now(location);
      final transport = PlanningTransport()
        ..tasks.addAll([
          task(
            'today',
            '今天要做',
            due: tz.TZDateTime(location, now.year, now.month, now.day, 23, 59),
          ),
          task(
            'tomorrow',
            '明天再做',
            due: tz.TZDateTime(
              location,
              now.year,
              now.month,
              now.day + 1,
              0,
              1,
            ),
          ),
          task(
            'yesterday',
            '昨天未做',
            due: tz.TZDateTime(location, now.year, now.month, now.day - 1),
          ),
          task('undated', '没有日期'),
          task('important', '重要事项', important: true),
          task('done', '普通已完成', status: 'completed'),
          task('star-done', '重要已完成', status: 'completed', important: true),
        ]);
      await showPlan(tester, transport);
      await tester.tap(find.text('当天'));
      await tester.pumpAndSettle();
      expect(find.text('今天要做'), findsOneWidget);
      for (final title in ['明天再做', '昨天未做', '没有日期']) {
        expect(find.text(title), findsNothing);
      }
      await tester.tap(find.text('重要'));
      await tester.pumpAndSettle();
      expect(find.text('重要事项'), findsOneWidget);
      expect(find.text('已完成 1'), findsOneWidget);
      await tester.tap(find.text('已完成 1'));
      await tester.pumpAndSettle();
      expect(find.text('重要已完成'), findsOneWidget);
      expect(find.text('普通已完成'), findsNothing);
    },
  );

  testWidgets(
    'the calendar badge shows whole-list totals and follows every change',
    (tester) async {
      final location = tz.getLocation('Asia/Shanghai');
      final now = tz.TZDateTime.now(location);
      final transport = PlanningTransport()
        ..tasks.addAll([
          task(
            'today',
            '今天要办',
            due: tz.TZDateTime(location, now.year, now.month, now.day, 9),
          ),
          task(
            'late',
            '过期没办',
            due: tz.TZDateTime(location, now.year, now.month, now.day - 2),
            important: true,
          ),
          task(
            'next',
            '明天再办',
            due: tz.TZDateTime(location, now.year, now.month, now.day + 1),
          ),
          task('undated', '还没定时间'),
          task(
            'done',
            '今天办完了',
            due: tz.TZDateTime(location, now.year, now.month, now.day, 8),
            status: 'completed',
          ),
        ]);
      await showPlan(tester, transport);
      // 日历右上角的徽标读全量统计：本页列表只有前 50 条，完成与明天的都不算进来。
      expect(find.text('今天 1'), findsOneWidget);
      // 不再用亮红色「逾期 N」催办，今天那条始终是个浅底数字。
      expect(find.text('逾期 1'), findsNothing);
      expect(chipColor(tester, '今天 1'), mint);

      await addTask(tester, '随手记下的一件事');
      await saveTask(tester);
      await backToBadge(tester);
      // 当天视图里新建会预填今天，badge 跟着从 1 数到 2。
      expect(find.text('今天 2'), findsOneWidget);

      await showAll(tester);
      final finishToday = find.bySemanticsLabel('完成待办：今天要办');
      await tester.ensureVisible(finishToday);
      await tester.tap(finishToday);
      await tester.pumpAndSettle();
      await backToBadge(tester);
      expect(find.text('今天 1'), findsOneWidget); // 办完了也照样回答，只是数字变小
      expect(find.text('逾期 1'), findsNothing);

      final finishLate = find.bySemanticsLabel('完成待办：过期没办');
      await tester.ensureVisible(finishLate);
      await tester.tap(finishLate);
      await tester.pumpAndSettle();
      await backToBadge(tester);
      expect(find.text('逾期 1'), findsNothing); // 逾期清零后也不再出现
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'planning opens on the current day instead of the list left behind',
    (tester) async {
      final location = tz.getLocation('Asia/Shanghai');
      final now = tz.TZDateTime.now(location);
      final transport = PlanningTransport()
        ..tasks.addAll([
          task(
            'today',
            '今天要做',
            due: tz.TZDateTime(location, now.year, now.month, now.day, 10),
          ),
          task('undated', '还没定时间'),
        ]);
      await showPlan(tester, transport);
      expect(find.text('今天要做'), findsOneWidget);
      expect(find.text('还没定时间'), findsNothing);
      await showAll(tester);
      expect(find.text('还没定时间'), findsOneWidget);
    },
  );

  testWidgets('the badge answers even on a clear day', (tester) async {
    await showPlan(tester, PlanningTransport());
    expect(find.text('今天 0'), findsOneWidget);
    expect(find.textContaining('逾期'), findsNothing);
  });

  testWidgets('a failed count hides the badge without touching the todo list', (
    tester,
  ) async {
    final failing = PlanningTransport()
      ..tasks.add(task('one', '照常显示'))
      ..failSummary = true;
    await showPlan(tester, failing);
    await showAll(tester);
    expect(find.text('照常显示'), findsOneWidget);
    expect(find.text('今天 1'), findsNothing);
    expect(find.text('计数暂不可用'), findsNothing);
  });

  testWidgets('the badge counts the whole list while the page loads one page', (
    tester,
  ) async {
    final location = tz.getLocation('Asia/Shanghai');
    final now = tz.TZDateTime.now(location);
    final oversized = PlanningTransport()
      ..tasks.addAll([
        for (var i = 0; i < 60; i++)
          task(
            '$i',
            '待办 $i',
            due: tz.TZDateTime(location, now.year, now.month, now.day, 12),
          ),
      ]);
    await showPlan(tester, oversized);
    // 列表只翻到前 50 条，徽标说的仍是后端的 60。
    expect(find.text('今天 60'), findsOneWidget);
  });

  testWidgets(
    'completion can be reopened and restored with the latest version',
    (tester) async {
      final transport = PlanningTransport()..tasks.add(task('one', '整理桌面'));
      await showPlan(tester, transport);
      await showAll(tester); // 未排期的事情不在当天列里
      expect(find.bySemanticsLabel('完成待办：整理桌面'), findsOneWidget);
      expect(find.bySemanticsLabel('查看待办：整理桌面'), findsOneWidget);
      await tester.tap(find.bySemanticsLabel('完成待办：整理桌面'));
      await tester.pumpAndSettle();
      expect(transport.tasks.single['status'], 'completed');
      expect(find.text('从一件小事开始'), findsNothing);
      await tester.tap(find.text('已完成 1'));
      await tester.pumpAndSettle();
      await tester.tap(find.bySemanticsLabel('恢复待办：整理桌面'));
      await tester.pumpAndSettle();
      expect(transport.tasks.single['status'], 'pending');
      expect(find.text('整理桌面'), findsOneWidget);
    },
  );

  testWidgets(
    'tomorrow deadline is sent at the user timezone and failures keep input',
    (tester) async {
      final transport = PlanningTransport()..failCreate = true;
      await showPlan(tester, transport);
      await addTask(tester, '明天交材料');
      await tester.tap(find.widgetWithText(ChoiceChip, '明天'));
      await tester.pumpAndSettle();
      await saveTask(tester);
      expect(find.textContaining('网络暂不可用'), findsOneWidget);
      expect(find.widgetWithText(TextField, '明天交材料'), findsOneWidget);
      transport.failCreate = false;
      await saveTask(tester);
      final due = tz.TZDateTime.from(
        DateTime.parse(transport.creates.last['due_at'] as String),
        tz.getLocation('Asia/Shanghai'),
      );
      final now = tz.TZDateTime.now(tz.getLocation('Asia/Shanghai'));
      expect(
        [due.year, due.month, due.day, due.hour, due.minute],
        [
          DateTime(now.year, now.month, now.day + 1).year,
          DateTime(now.year, now.month, now.day + 1).month,
          DateTime(now.year, now.month, now.day + 1).day,
          23,
          59,
        ],
      );
      expect(transport.tasks, hasLength(1));
    },
  );

  testWidgets(
    'adding within a list preserves list context and optional settings',
    (tester) async {
      final transport = PlanningTransport()
        ..lists.add({
          'id': 'work',
          'title': '工作',
          'position': 0,
          'created_at': '2026-11-18T00:00:00Z',
        });
      await showPlan(tester, transport);
      await tester.tap(find.text('清单'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('添加到工作'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, '待办名称'), '周报');
      expect(find.text('收起更多设置'), findsOneWidget);
      await tester.enterText(find.widgetWithText(TextField, '例如 25'), '25');
      final repeat = find.byType(DropdownButtonFormField<String>).last;
      await tester.ensureVisible(repeat);
      await tester.pumpAndSettle();
      await tester.tap(repeat);
      await tester.pumpAndSettle();
      await tester.tap(find.text('每周').last);
      await tester.pumpAndSettle();
      await saveTask(tester);
      expect(transport.creates.single, {
        'title': '周报',
        'estimated_minutes': 25,
        'list_id': 'work',
        'recurrence': 'weekly',
      });
      expect(find.text('周报'), findsOneWidget);
    },
  );

  testWidgets(
    'task details save edited text and close without controller lifecycle errors',
    (tester) async {
      final originalDue = DateTime.utc(2026, 11, 1, 6, 30);
      final transport = PlanningTransport()
        ..tasks.add(task('editable', '编辑前的待办', due: originalDue));
      await showPlan(tester, transport, timezone: 'America/New_York');
      await showAll(tester); // 这条待办的日期不是今天，默认视图里没有
      await tester.ensureVisible(find.text('编辑前的待办'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('编辑前的待办'));
      await tester.pumpAndSettle();
      final field = find
          .descendant(
            of: find.byType(AlertDialog),
            matching: find.byType(TextField),
          )
          .first;
      await tester.enterText(field, '编辑后的待办');
      await tester.tap(find.widgetWithText(FilledButton, '保存'));
      await tester.pumpAndSettle();
      expect(transport.tasks.single['title'], '编辑后的待办');
      expect(
        DateTime.parse(transport.tasks.single['due_at'] as String)
            .isAtSameMomentAs(originalDue),
        isTrue,
      );
      expect(find.byType(AlertDialog), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'calendar title keeps whole-week and whole-month task views available',
    (tester) async {
      final location = tz.getLocation('Asia/Shanghai');
      final now = tz.TZDateTime.now(location);
      final adjacent = DateTime(
        now.year,
        now.month,
        now.day + (now.weekday == 7 ? -1 : 1),
      );
      final monthOther = DateTime(now.year, now.month, now.day > 15 ? 1 : 28);
      final transport = PlanningTransport()
        ..tasks.addAll([
          task(
            'selected',
            '选中日期事项',
            due: tz.TZDateTime(location, now.year, now.month, now.day, 18),
          ),
          task(
            'week',
            '同周另一日事项',
            due: tz.TZDateTime(
              location,
              adjacent.year,
              adjacent.month,
              adjacent.day,
              18,
            ),
          ),
          task(
            'month',
            '同月另一周事项',
            due: tz.TZDateTime(
              location,
              monthOther.year,
              monthOther.month,
              monthOther.day,
              18,
            ),
          ),
        ]);
      await showPlan(tester, transport);
      await tester.tap(find.byTooltip('查看整周待办'));
      await tester.pumpAndSettle();
      expect(find.text('选中日期事项'), findsOneWidget);
      expect(find.text('同周另一日事项'), findsOneWidget);
      expect(find.text('同月另一周事项'), findsNothing);
      await tester.tap(find.text('月视图'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('查看整月待办'));
      await tester.pumpAndSettle();
      expect(find.text('整月待办'), findsOneWidget);
      expect(find.text('选中日期事项'), findsOneWidget);
      expect(find.text('同月另一周事项'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'week is expanded by default and month shares date selection and task creation',
    (tester) async {
      final location = tz.getLocation('Asia/Shanghai');
      final now = tz.TZDateTime.now(location);
      final next = DateTime(now.year, now.month, now.day + 7);
      final transport = PlanningTransport()
        ..tasks.add(
          task(
            'next',
            '下周的待办',
            due: tz.TZDateTime(
              location,
              next.year,
              next.month,
              next.day,
              23,
              59,
            ),
          ),
        );
      await showPlan(tester, transport);
      expect(find.byTooltip('下一周'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('^选择日期：')), findsNWidgets(7));
      await tester.tap(find.byTooltip('下一周'));
      await tester.pumpAndSettle();
      expect(find.text('下周的待办'), findsOneWidget);
      await tester.tap(find.text('月视图'));
      await tester.pumpAndSettle();
      expect(find.byTooltip('下个月'), findsOneWidget);
      expect(find.text('下周的待办'), findsOneWidget);
      final other = DateTime(next.year, next.month, next.day + 1);
      final key =
          'calendar-date-${other.year}-${other.month.toString().padLeft(2, '0')}-${other.day.toString().padLeft(2, '0')}';
      await tester.tap(find.byKey(ValueKey(key)));
      await tester.pumpAndSettle();
      expect(find.text('下周的待办'), findsNothing);
      await addTask(tester, '选中日期新建');
      await saveTask(tester);
      final due = tz.TZDateTime.from(
        DateTime.parse(transport.creates.single['due_at'] as String),
        location,
      );
      expect(
        [due.year, due.month, due.day],
        [other.year, other.month, other.day],
      );
      expect(find.text('选中日期新建'), findsOneWidget);
      await tester.ensureVisible(find.text('周视图'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('周视图'));
      await tester.pumpAndSettle();
      expect(find.text('选中日期新建'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('^选择日期：')), findsNWidgets(7));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'calendar loads a selected week beyond the first page of all tasks',
    (tester) async {
      final location = tz.getLocation('Asia/Shanghai');
      final now = tz.TZDateTime.now(location);
      final due = tz.TZDateTime(location, now.year, now.month, now.day + 7, 18);
      final transport = PlanningTransport()
        ..tasks.addAll([
          for (var index = 0; index < 55; index++)
            task('undated-$index', '未安排 $index'),
          task('beyond-page', '下一周较早保存的待办', due: due),
        ]);
      await showPlan(tester, transport);
      expect(find.text('下一周较早保存的待办'), findsNothing);
      await tester.tap(find.byTooltip('下一周'));
      await tester.pumpAndSettle();
      expect(find.text('下一周较早保存的待办'), findsOneWidget);
      expect(find.text('未安排 0'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'week navigation crosses a year and today restores the profile calendar day',
    (tester) async {
      final now = tz.TZDateTime.now(tz.getLocation('Asia/Shanghai'));
      await showPlan(tester, PlanningTransport());
      await tester.tap(find.text('月视图'));
      await tester.pumpAndSettle();
      for (var i = 0; i < 12 - now.month; i++) {
        await tester.tap(find.byTooltip('下个月'));
        await tester.pumpAndSettle();
      }
      final december = DateTime(now.year, 12, 31);
      await tester.tap(
        find.byKey(ValueKey('calendar-date-${december.year}-12-31')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('周视图'));
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('下一周'));
      await tester.pumpAndSettle();
      expect(find.text('${now.year + 1}年1月'), findsOneWidget);
      await tester.tap(find.byTooltip('回到今天'));
      await tester.pumpAndSettle();
      expect(find.text('${now.year}年${now.month}月'), findsOneWidget);
      expect(find.bySemanticsLabel(RegExp('^选择日期：')), findsNWidgets(7));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'narrow screen and large text keep rows and advanced form usable with keyboard',
    (tester) async {
      final transport = PlanningTransport()
        ..tasks.add({
          ...task('long', '准备一个比较长的课题汇报标题并整理所有相关资料', important: true),
          'estimated_minutes': 45,
          'total_steps': 6,
          'done_steps': 2,
          'recurrence': 'weekly',
        });
      await showPlan(tester, transport, width: 320, scale: 1.5);
      expect(tester.takeException(), isNull);
      await addTask(tester, '小屏添加');
      tester.view.viewInsets = const FakeViewPadding(bottom: 280);
      addTearDown(tester.view.resetViewInsets);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('更多设置'));
      await tester.tap(find.text('更多设置'));
      await tester.pumpAndSettle();
      await saveTask(tester);
      expect(transport.creates.single['title'], '小屏添加');
      expect(tester.takeException(), isNull);
    },
  );
}
