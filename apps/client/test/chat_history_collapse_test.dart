import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/features/agent/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

Map<String, dynamic> message(
  int sequence,
  String content, {
  String role = 'user',
  String? id,
}) => {
  'id': id ?? 'm$sequence',
  'role': role,
  'content': content,
  'created_at': '2026-11-19T00:00:00Z',
  'sequence': sequence,
};

/// 只回答对话读写：发出的一问一答排在历史之后，好让"本轮"和"更早"分得开。
class HistoryTransport implements ApiTransport {
  HistoryTransport({required this.history});
  final List<Map<String, dynamic>> history;
  final sent = <Map>[];
  int get nextSequence => history.length + sent.length * 2 + 1;

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      const Stream.empty();

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/agent/messages')) {
      if (method == 'POST') {
        final text = (body as Map)['content'] as String;
        sent.add(body);
        final turn = nextSequence;
        return TransportResponse(
          200,
          jsonEncode([
            message(turn, text, id: 'new-user-${sent.length}'),
            message(turn + 1, '好的', role: 'assistant', id: 'new-reply-$turn'),
          ]),
        );
      }
      return TransportResponse(200, jsonEncode(history));
    }
    return const TransportResponse(200, '[]');
  }

  @override
  Future<void> clear() async {}
  @override
  void close() {}
}

Future<AgentController> openChat(HistoryTransport transport) async {
  final controller = AgentController(
    ApiClient(transport: transport, baseUrl: 'http://localhost'),
    userId: 'u',
  );
  await controller.load();
  addTearDown(controller.dispose);
  return controller;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test(
    'first outgoing message enters chat before the server returns a message',
    () async {
      final controller = await openChat(HistoryTransport(history: []));
      expect(controller.showsPanel, isTrue);
      controller.draft.text = '第一句';
      final sending = controller.send();
      expect(controller.showsPanel, isFalse);
      expect(controller.pendingText, '第一句');
      expect(controller.draft.text, isEmpty);
      await sending;
    },
  );

  test(
    'sending folds the earlier chat away and one tap brings it back',
    () async {
      final transport = HistoryTransport(
        history: [for (var i = 1; i <= 4; i++) message(i, '很久以前 $i')],
      );
      final controller = await openChat(transport);
      expect(controller.messages.length, 4);

      controller.draft.text = '现在要问的一句';
      await controller.send();

      // 默认清空历史：首屏只剩本轮，更早的要点开才铺开。
      expect(controller.visibleMessages.map((m) => m.content).toList(), [
        '现在要问的一句',
        '好的',
      ]);
      expect(controller.canExpandHistory, isTrue);

      controller.showHistory();
      expect(controller.visibleMessages.length, 6);
    },
  );

  test('a first message has nothing to fold', () async {
    final controller = await openChat(HistoryTransport(history: []));
    controller.draft.text = '第一句';
    await controller.send();
    expect(controller.visibleMessages.length, 2);
    expect(controller.canExpandHistory, isFalse);
  });

  test(
    'revising an older message keeps that older message on screen',
    () async {
      final transport = HistoryTransport(
        history: [for (var i = 1; i <= 4; i++) message(i, '很久以前 $i')],
      );
      final controller = await openChat(transport);
      // 编辑重发改的是本轮之前的旧消息，按"只留本轮"折起来正好把它藏掉。
      await controller.editMessage(controller.messages.first);
      controller.draft.text = '很久以前 1 改一下';
      await controller.send();

      expect(controller.historyCollapsed, isFalse);
      expect(controller.visibleMessages.first.content, '很久以前 1');
      expect(transport.sent.single['revises_message_id'], 'm1');
    },
  );
}
