import 'dart:async';
import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/agent/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

Map<String, dynamic> card({String status = 'pending'}) => {
  'id': 'card-1',
  'title': '开始专注',
  'tool': 'start_focus',
  'arguments': {'minutes': 20},
  'evidence': {},
  'status': status,
  'version': 1,
  'expires_at': '2099-01-01T00:00:00Z',
  'source_message_id': 'u1',
  'result': status == 'executed'
      ? {'client_action': 'start_focus', 'minutes': 20}
      : null,
};

class ChatTransport extends ApiTransport {
  final rows = <Map<String, dynamic>>[
    {
      'id': 'u1',
      'role': 'user',
      'content': '20分钟',
      'sequence': 1,
      'request_id': 'original-request',
      'created_at': '2026-11-18T00:00:00Z',
      'actions': [card()],
    },
    {
      'id': 'a1',
      'role': 'assistant',
      'content': '请确认操作卡',
      'sequence': 2,
      'parent_message_id': 'u1',
      'created_at': '2026-11-18T00:00:01Z',
    },
  ];
  final sent = <Map<String, dynamic>>[];
  final deleted = <String>[];
  String mode = 'fallback';
  bool failActions = false;
  Completer<void>? stop;
  Completer<void>? replyGate;
  Map<String, dynamic> userFor(Map<String, dynamic> body) {
    final existing = rows
        .where((row) => row['request_id'] == body['request_id'])
        .firstOrNull;
    if (existing != null) return existing;
    if (body['revises_message_id'] != null) {
      for (final row in rows.where(
        (row) => row['id'] == body['revises_message_id'],
      )) {
        for (final action in (row['actions'] as List? ?? [])) {
          if (action['status'] == 'pending') action['status'] = 'dismissed';
        }
      }
    }
    final user = <String, dynamic>{
      'id': 'u${rows.length + 1}',
      'role': 'user',
      'content': body['content'],
      'sequence': rows.length + 1,
      'created_at': '2026-11-18T00:02:00Z',
      'request_id': body['request_id'],
      'revision_of': body['revises_message_id'],
    };
    rows.add(user);
    return user;
  }

  Map<String, dynamic> replyFor(Map<String, dynamic> user) {
    final existing = rows
        .where((row) => row['parent_message_id'] == user['id'])
        .firstOrNull;
    if (existing != null) return existing;
    final reply = <String, dynamic>{
      'id': 'a${rows.length + 1}',
      'role': 'assistant',
      'content': '新的回复',
      'sequence': rows.length + 1,
      'created_at': '2026-11-18T00:02:01Z',
      'parent_message_id': user['id'],
    };
    rows.add(reply);
    return reply;
  }

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/messages') && method == 'GET') {
      return TransportResponse(200, jsonEncode(rows));
    }
    if (uri.path.endsWith('/actions')) {
      if (failActions) {
        return const TransportResponse(503, '{"error":{"message":"offline"}}');
      }
      return TransportResponse(
        200,
        jsonEncode(
          rows
              .expand((r) => (r['actions'] as List? ?? []))
              .where((a) => a['status'] == 'pending')
              .toList(),
        ),
      );
    }
    if (uri.path.endsWith('/briefing')) {
      return const TransportResponse(200, 'null');
    }
    if (uri.path.endsWith('/stop')) {
      stop?.complete();
      return const TransportResponse(200, '{"stopped":true}');
    }
    if (method == 'DELETE') {
      deleted.add(uri.path);
      final id = uri.pathSegments.last;
      rows.removeWhere((r) => r['id'] == id || r['parent_message_id'] == id);
      return const TransportResponse(204, '');
    }
    final data = Map<String, dynamic>.from(body as Map);
    sent.add(data);
    final user = userFor(data);
    return TransportResponse(201, jsonEncode([user, replyFor(user)]));
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) async* {
    if (mode == 'fallback') return;
    final data = Map<String, dynamic>.from(body as Map);
    sent.add(data);
    final user = userFor(data);
    yield jsonEncode({'event': 'meta', 'user': user});
    if (replyGate != null) await replyGate!.future;
    if (mode == 'error') {
      yield jsonEncode({'event': 'error', 'message': '生成失败'});
      return;
    }
    if (mode == 'truncated') return;
    if (mode == 'active') {
      stop = Completer<void>();
      await stop!.future;
      yield jsonEncode({'event': 'stopped'});
      return;
    }
    yield jsonEncode({'event': 'delta', 'text': '新的回复'});
    yield jsonEncode({'event': 'done', 'message': replyFor(user)});
  }

  @override
  Future<void> clear() async {}
  @override
  void close() {}
}

AgentController controller(
  ChatTransport transport, {
  String? user,
  String base = 'http://localhost',
}) => AgentController(
  ApiClient(transport: transport, baseUrl: base),
  userId: user,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test(
    'send clears immediately and a new identical draft survives the reply',
    () async {
      final transport = ChatTransport()
        ..mode = 'complete'
        ..replyGate = Completer<void>();
      final c = controller(transport);
      await c.load();
      c.draft.text = '同一句话';
      final sending = c.send();
      expect(c.draft.text, isEmpty);
      expect(c.pendingText, '同一句话');
      expect(c.busy, isTrue);
      c.draft.text = '同一句话';
      transport.replyGate!.complete();
      await sending;
      expect(c.draft.text, '同一句话');
      expect(
        c.messages.where((m) => m.role == 'user' && m.content == '同一句话').length,
        1,
      );
      c.dispose();
    },
  );

  test(
    'failed in-flight request and a newer draft survive refresh and retry',
    () async {
      final transport = ChatTransport()
        ..mode = 'error'
        ..replyGate = Completer<void>();
      final c = controller(transport, user: 'retry-user');
      await c.load();
      c.draft.text = '原请求';
      final sending = c.send();
      c.draft.text = '下一条草稿';
      transport.replyGate!.complete();
      await sending;
      expect(c.draft.text, '下一条草稿');
      await Future<void>.delayed(const Duration(milliseconds: 350));
      c.dispose();
      final restored = controller(transport, user: 'retry-user');
      await restored.load();
      expect(restored.draft.text, '下一条草稿');
      transport.mode = 'complete';
      transport.replyGate = null;
      await restored.retryFailed();
      expect(
        transport.sent.first['request_id'],
        transport.sent.last['request_id'],
      );
      expect(restored.draft.text, '下一条草稿');
      expect(
        restored.messages
            .where((m) => m.role == 'user' && m.content == '原请求')
            .length,
        1,
      );
      restored.dispose();
    },
  );

  test('editing is non-destructive, can be cancelled, and only supersedes pending cards when sent', () async {
    final transport = ChatTransport();
    final c = controller(transport);
    await c.load();
    c.draft.text = '尚未发送的草稿';
    await c.editMessage(c.messages.first);
    expect(transport.deleted, isEmpty);
    c.cancelEditing();
    expect(c.draft.text, '尚未发送的草稿');
    expect(c.messages.length, 2);
    await c.editMessage(c.messages.first);
    c.draft.text = '改为25分钟';
    await c.send();
    expect(transport.sent.single['revises_message_id'], 'u1');
    expect(c.messages.first.content, '20分钟');
    expect(c.messages.length, 4);
    expect(c.actions.single.status, 'dismissed');
    expect(c.draft.text, isEmpty);
    expect(transport.deleted, isEmpty);
    c.dispose();
  });

  test('stream errors retain the request ID and retry preserves a newly typed draft', () async {
    final transport = ChatTransport()..mode = 'error';
    final c = controller(transport);
    await c.load();
    c.draft.text = '需要重试的消息';
    await c.send();
    expect(c.error, '生成失败');
    expect(c.draft.text, '需要重试的消息');
    c.draft.text = '下一条草稿';
    transport.mode = 'complete';
    await c.retryFailed();
    expect(transport.sent[0]['request_id'], transport.sent[1]['request_id']);
    expect(transport.sent[1]['content'], '需要重试的消息');
    expect(c.draft.text, '下一条草稿');
    expect(
      c.messages
          .where((m) => m.role == 'user' && m.content == '需要重试的消息')
          .length,
      1,
    );
    c.dispose();
  });

  test('interrupted responses are errors, while an explicit stop remains resumable after refresh', () async {
    final transport = ChatTransport()..mode = 'truncated';
    final c = controller(transport);
    await c.load();
    c.draft.text = 'unfinished';
    await c.send();
    expect(c.error, contains('中断'));
    transport.mode = 'active';
    final sending = c.retryFailed();
    while (transport.stop == null) {
      await Future<void>.delayed(Duration.zero);
    }
    await c.stopGeneration();
    await sending;
    expect(c.busy, isFalse);
    expect(c.notice, contains('已停止'));
    await c.load();
    final unfinished = c.messages.last;
    transport.mode = 'complete';
    await c.regenerate(unfinished);
    expect(transport.sent.last['request_id'], unfinished.request_id);
    expect(
      c.messages
          .where((m) => m.content == 'unfinished' && m.role == 'user')
          .length,
      1,
    );
    c.dispose();
  });

  test('account and server scoped drafts restore editing state and clear on logout', () async {
    final transport = ChatTransport();
    final c = controller(transport, user: 'alice');
    await c.load();
    c.draft.text = '原草稿';
    await c.editMessage(c.messages.first);
    c.draft.text = '修改到一半';
    await Future<void>.delayed(const Duration(milliseconds: 350));
    c.dispose();
    final restored = controller(transport, user: 'alice');
    await restored.load();
    expect(restored.draft.text, '修改到一半');
    expect(restored.editingMessage?.id, 'u1');
    restored.cancelEditing();
    expect(restored.draft.text, '原草稿');
    final other = controller(transport, user: 'bob');
    await other.load();
    expect(other.draft.text, isEmpty);
    final server = controller(
      transport,
      user: 'alice',
      base: 'http://another-server',
    );
    await server.load();
    expect(server.draft.text, isEmpty);
    await restored.clearDraft();
    restored.dispose();
    final cleared = controller(transport, user: 'alice');
    await cleared.load();
    expect(cleared.draft.text, isEmpty);
    other.dispose();
    server.dispose();
    cleared.dispose();
  });

  testWidgets(
    'historical cards remain beside their replies and failed refresh is visible',
    (tester) async {
      final transport = ChatTransport();
      transport.rows.first['actions'] = [card(status: 'executed')];
      final c = controller(transport);
      await c.load();
      expect(c.cardsFor(c.messages.first), isEmpty);
      expect(c.cardsFor(c.messages.last).single.status, 'executed');
      transport.failActions = true;
      await c.load();
      expect(c.actions.single.status, 'executed');
      expect(c.actionsError, isNotNull);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AgentPage(controller: c, navigate: (_) {}),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('已完成'), findsOneWidget);
      expect(find.widgetWithText(FilledButton, '开始专注'), findsNothing);
      expect(find.byTooltip('复制消息'), findsWidgets);
      expect(find.byTooltip('重新生成'), findsOneWidget);
      expect(find.text('操作卡暂时未能加载，请重试'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
      c.dispose();
    },
  );

  testWidgets(
    'deleting a round requires confirmation and preserves the composer draft',
    (tester) async {
      final transport = ChatTransport();
      final c = controller(transport);
      await c.load();
      // 刚打开应用是欢迎面板，这组用例要的是聊天态里的消息操作。
      c.closePanel();
      c.draft.text = '保留草稿';
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AgentPage(controller: c, navigate: (_) {}),
          ),
        ),
      );
      await tester.pumpAndSettle();
      Future<void> openDelete() async {
        await tester.tap(find.byTooltip('更多消息操作').first);
        await tester.pumpAndSettle();
        await tester.tap(find.text('删除这轮对话'));
        await tester.pumpAndSettle();
      }

      await openDelete();
      await tester.tap(find.text('取消'));
      await tester.pumpAndSettle();
      expect(transport.deleted, isEmpty);
      await openDelete();
      await tester.tap(find.text('确认删除'));
      await tester.pumpAndSettle();
      expect(transport.deleted.single, endsWith('/u1'));
      expect(c.messages, isEmpty);
      expect(c.draft.text, '保留草稿');
      await tester.pumpWidget(const SizedBox.shrink());
      c.dispose();
    },
  );

  testWidgets('the composer exposes edit mode and a visible cancel button', (
    tester,
  ) async {
    final c = controller(ChatTransport());
    await c.load();
    c.draft.text = '原来的草稿';
    await c.editMessage(c.messages.first);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AgentComposer(controller: c, onSend: () {}),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('编辑后作为新消息发送，原对话保留'), findsOneWidget);
    await tester.tap(find.text('取消编辑'));
    await tester.pumpAndSettle();
    expect(c.draft.text, '原来的草稿');
    expect(find.text('取消编辑'), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    c.dispose();
  });

  testWidgets(
    'Enter sends, Shift Enter keeps a multiline draft and composition is not submitted',
    (tester) async {
      final c = controller(ChatTransport());
      await c.load();
      var sent = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AgentComposer(
              controller: c,
              onSend: () {
                sent++;
              },
            ),
          ),
        ),
      );
      await tester.tap(find.byType(TextField));
      await tester.enterText(find.byType(TextField), '一行');
      await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
      expect(sent, 0);
      expect(c.draft.text, contains('\n'));
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      expect(sent, 1);
      c.draft.value = const TextEditingValue(
        text: 'pinyin',
        composing: TextRange(start: 0, end: 6),
      );
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      expect(sent, 1);
      await tester.pumpWidget(const SizedBox.shrink());
      c.dispose();
    },
  );
}
