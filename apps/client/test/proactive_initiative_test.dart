import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/app/app.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:material_ui/material_ui.dart';
import 'package:timezone/data/latest.dart' as tz;

import 'client_test.dart' as support;

/// 主页主动交互的替身服务：状态、今日三问、回答与先不用都按真实契约返回。
class InitiativeTransport extends support.FakeTransport {
  InitiativeTransport({this.due = true}) {
    loggedIn = true;
    plan = [
      _row('q1', 1, 'task_intent', '今天先推进哪一件？', 'choice', [
        '读完第三章',
        '整理实验数据',
      ], '今天到期 1 件'),
      _row(
        'q2',
        2,
        'energy',
        '现在精力怎么样？1 到 5 分。',
        'rating',
        [],
        '按你自报的分数记一笔，不诊断、不和人比较。',
      ),
      _row(
        'q3',
        3,
        'evening_note',
        '今天最想留下的一件是什么？',
        'text',
        [],
        '会按原话记成一条身心自报。',
      ),
    ];
  }
  final bool due;
  late List<Map<String, dynamic>> plan;
  final answers = <Map<String, dynamic>>[];
  final dismissals = <String>[];

  /// 指定当前该问哪一条，用来模拟不同的钟点；不指定时取今天还没回答的第一条。
  String? questionId;
  bool legacyServer = false;

  /// 明日预告也要挂得上系统闹钟，但主页不能把它显示成"下一问几点"。
  bool previewTomorrow = false;

  /// 主页的主体：到期提醒与主动关心。关掉它才能验证"没话可说"时卡片是什么样。
  bool withNotices = true;

  List<Map<String, dynamic>> get notices => withNotices
      ? const [
          {'kind': 'deadline', 'text': '「实验报告」2 天后到期，提前留点时间。'},
          {'kind': 'caring', 'text': '夜已经很深了，今天没做完的先放着，剩下的明早再说。'},
        ]
      : const [];

  Map<String, dynamic>? get currentQuestion {
    if (!due) return null;
    final waiting = plan
        .where((item) => item['status'] == 'pending')
        .where((item) => questionId == null || item['id'] == questionId)
        .toList();
    return waiting.isEmpty ? null : waiting.first;
  }

  Map<String, dynamic> _row(
    String id,
    int slot,
    String kind,
    String question,
    String prompt,
    List<String> options,
    String note, [
    String status = 'pending',
    Map<String, dynamic>? answer,
  ]) => {
    'id': id,
    'slot': slot,
    'kind': kind,
    'question': question,
    'prompt': prompt,
    'options': options,
    'planned_at': DateTime.now().toUtc().toIso8601String(),
    'status': status,
    'answer': answer,
    'evidence_note': note,
  };

  Map<String, dynamic> get initiative => {
    'state': {
      'text': '今天已经记下 3 笔，完成 1 件。（截至 10:00）',
      'as_of': DateTime.now().toUtc().toIso8601String(),
      'timezone': 'Asia/Shanghai',
      'has_records': true,
    },
    'question': currentQuestion,
    'notices': notices,
    'plan': plan,
    'upcoming': previewTomorrow
        ? [
            for (final item in plan)
              {
                ...item,
                'planned_at': DateTime.now()
                    .add(const Duration(days: 1))
                    .toUtc()
                    .toIso8601String(),
              },
          ]
        : <Map<String, dynamic>>[],
  };

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    calls.add('$method ${uri.path}');
    if (legacyServer && uri.path.endsWith('/agent/initiative')) {
      return const TransportResponse(404, '{"detail":"Not Found"}');
    }
    if (uri.path.endsWith('/agent/actions')) {
      return const TransportResponse(200, '[]');
    }
    if (uri.path.endsWith('/agent/briefing')) {
      return const TransportResponse(200, 'null');
    }
    if (uri.path.endsWith('/agent/initiative')) {
      return TransportResponse(200, jsonEncode(initiative));
    }
    final answered = RegExp(r'/agent/inquiries/(.+)/answer$')
        .firstMatch(uri.path);
    if (answered != null) {
      final payload = Map<String, dynamic>.from(body as Map);
      answers.add(payload);
      plan = [
        for (final item in plan)
          if (item['id'] == answered.group(1))
            {
              ...item,
              'status': 'answered',
              'answer': payload.containsKey('option')
                  ? {'option': payload['option']}
                  : payload.containsKey('rating')
                  ? {'rating': payload['rating']}
                  : {'text': payload['text']},
            }
          else
            item,
      ];
      return TransportResponse(
        200,
        jsonEncode(
          plan.where((item) => item['id'] == answered.group(1)).toList().first,
        ),
      );
    }
    final dismissed = RegExp(r'/agent/inquiries/(.+)/dismiss$')
        .firstMatch(uri.path);
    if (dismissed != null) {
      dismissals.add(dismissed.group(1)!);
      plan = [
        for (final item in plan)
          if (item['id'] == dismissed.group(1))
            {...item, 'status': 'dismissed'}
          else
            item,
      ];
      return const TransportResponse(200, '{"ok":true}');
    }
    return super.send(method, uri, body);
  }
}

Future<void> open(WidgetTester tester, InitiativeTransport transport) async {
  tester.view.physicalSize = const Size(390, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    JiawohengApp(
      api: ApiClient(transport: transport, baseUrl: 'http://localhost'),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> openHomeCard(WidgetTester tester, String id) async {
  for (var attempt = 0; attempt < 8; attempt++) {
    if (find.byKey(ValueKey('card-stack-front-$id')).evaluate().isNotEmpty) {
      return;
    }
    final next = find.byTooltip('下一张卡片');
    await tester.ensureVisible(next);
    await tester.pumpAndSettle();
    await tester.tap(next);
    await tester.pumpAndSettle();
  }
  fail('Card $id was not reachable');
}

Future<void> openQuestion(WidgetTester tester) =>
    openHomeCard(tester, 'question');

/// 时刻、槽位、额度、"从哪儿开始"都是机制，不是用户要看的东西：主页一处都不许出现。
void expectNoMechanismOnHome() {
  expect(find.textContaining('下一问在'), findsNothing);
  expect(find.textContaining('还没问'), findsNothing);
  expect(find.textContaining('再问'), findsNothing);
  expect(find.textContaining('3 问'), findsNothing);
  expect(find.text('从这里开始'), findsNothing);
  expect(find.text('可以试试'), findsNothing);
  expect(
    find.byWidgetPredicate(
      (widget) =>
          widget is Text &&
          RegExp(r'\d{2}:\d{2} · ').hasMatch(widget.data ?? ''),
    ),
    findsNothing,
  );
}

void main() {
  setUpAll(tz.initializeTimeZones);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets('the home panel opens with the agent stating what it sees', (
    tester,
  ) async {
    final transport = InitiativeTransport();
    await open(tester, transport);
    expect(
      transport.calls.any((call) => call.endsWith('/agent/initiative')),
      isTrue,
    );
    expect(find.text('今天已经记下 3 笔，完成 1 件。（截至 10:00）'), findsOneWidget);
    // 主页的主体是提醒与关心，不是"从这里开始"那类引导。
    expect(find.text('「实验报告」2 天后到期，提前留点时间。'), findsOneWidget);
    expect(find.text('夜已经很深了，今天没做完的先放着，剩下的明早再说。'), findsOneWidget);
    await openQuestion(tester);
    expect(find.text('今天先推进哪一件？'), findsOneWidget);
    expect(find.text('今天到期 1 件'), findsOneWidget);
    expectNoMechanismOnHome();
    // 首屏由智能体开场，不再出现"想聊点什么？"这类被动问候。
    expect(find.textContaining('想聊点什么'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'a deadline reminder opens the plan page instead of talking about itself',
    (tester) async {
      await open(tester, InitiativeTransport());
      await tester.tap(find.text('「实验报告」2 天后到期，提前留点时间。'));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('agent-welcome')), findsNothing);
    },
  );

  testWidgets(
    'choosing an option answers that question and moves to the next one',
    (tester) async {
      final transport = InitiativeTransport();
      await open(tester, transport);
      await openQuestion(tester);
      final choice = find.widgetWithText(OutlinedButton, '读完第三章');
      await tester.ensureVisible(choice);
      await tester.tap(choice);
      await tester.pumpAndSettle();
      expect(transport.answers, [
        {'option': '读完第三章'},
      ]);
      expect(transport.plan.first['status'], 'answered');
      // 同一张卡接着问已到点的下一条，不问完不空转。
      expect(find.text('今天先推进哪一件？'), findsNothing);
      expect(find.text('现在精力怎么样？1 到 5 分。'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('a rating answer sends exactly the number that was tapped', (
    tester,
  ) async {
    final transport = InitiativeTransport()..questionId = 'q2';
    await open(tester, transport);
    await openQuestion(tester);
    final three = find.widgetWithText(OutlinedButton, '3');
    await tester.ensureVisible(three);
    await tester.tap(three);
    await tester.pumpAndSettle();
    expect(transport.answers, [
      {'rating': 3},
    ]);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a written answer is sent as the exact sentence the user typed', (
    tester,
  ) async {
    final transport = InitiativeTransport()..questionId = 'q3';
    await open(tester, transport);
    await openQuestion(tester);
    await tester.enterText(
      find.widgetWithText(TextField, '一句话就好'),
      '把实验数据整理完了',
    );
    await tester.tap(find.text('记下'));
    await tester.pumpAndSettle();
    expect(transport.answers, [
      {'text': '把实验数据整理完了'},
    ]);
    // 这句原话只按用户写的存，不猜评分；问完了也不解释机制、不报时刻。
    expectNoMechanismOnHome();
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('先不用 closes only the question the user looked at', (
    tester,
  ) async {
    final transport = InitiativeTransport();
    await open(tester, transport);
    await openQuestion(tester);
    final later = find.widgetWithText(TextButton, '先不用');
    await tester.ensureVisible(later);
    await tester.tap(later);
    await tester.pumpAndSettle();
    expect(transport.dismissals, ['q1']);
    expect(transport.answers, isEmpty);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'the home page never shows the asking schedule, only what it asks now',
    (tester) async {
      await open(
        tester,
        InitiativeTransport(due: false)..previewTomorrow = true,
      );
      // 没到点也没关系：主页说的是提醒与关心，不是"下一问几点"。
      expect(find.text('「实验报告」2 天后到期，提前留点时间。'), findsOneWidget);
      expectNoMechanismOnHome();
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'the card stays quiet when there is nothing to remind and nothing to ask',
    (tester) async {
      await open(tester, InitiativeTransport(due: false)..withNotices = false);
      expect(find.text('这会儿没什么要问的，你先忙。'), findsOneWidget);
      expectNoMechanismOnHome();
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('an older server without the endpoint keeps the previous panel', (
    tester,
  ) async {
    final transport = InitiativeTransport()..legacyServer = true;
    await open(tester, transport);
    expect(find.byKey(const ValueKey('agent-welcome')), findsOneWidget);
    expect(find.textContaining('想聊点什么'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('the asking times are handed to the system alarm channel', (
    tester,
  ) async {
    const channel = MethodChannel('jiawoheng/proactive');
    final delivered = <Map<Object?, Object?>>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          if (call.method == 'apply') {
            delivered.addAll(
              (call.arguments['reminders'] as List)
                  .cast<Map<Object?, Object?>>(),
            );
            return {'notifications': true, 'exact': true};
          }
          return null;
        });
    addTearDown(
      () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, null),
    );
    await open(tester, InitiativeTransport());
    await tester.pumpAndSettle();
    expect(delivered.length, 3);
    expect(delivered.map((row) => row['id']), containsAll(['q1', 'q2', 'q3']));
    expect(delivered.first['question'], '今天先推进哪一件？');
    expect(
      DateTime.fromMillisecondsSinceEpoch(
        delivered.first['at'] as int,
        isUtc: true,
      ).isAfter(DateTime.now().toUtc().subtract(const Duration(minutes: 1))),
      isTrue,
    );
    // 通知栏可用时不多这一行提示。
    expect(find.textContaining('系统通知没开权限'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('the card admits it cannot reach the notification shade', (
    tester,
  ) async {
    const channel = MethodChannel('jiawoheng/proactive');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          if (call.method == 'apply') {
            return {'notifications': false, 'exact': true};
          }
          return null;
        });
    addTearDown(
      () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, null),
    );
    await open(tester, InitiativeTransport(due: false));
    await tester.pumpAndSettle();
    // 未授权不假装系统会提醒：主页照常说该提醒的，只是把少了什么写在同一张卡上。
    expect(find.text('「实验报告」2 天后到期，提前留点时间。'), findsOneWidget);
    expect(find.textContaining('系统通知没开权限'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
