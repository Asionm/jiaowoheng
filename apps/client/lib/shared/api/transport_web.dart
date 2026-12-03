import 'dart:convert';
import 'dart:js_interop';

import 'package:http/browser_client.dart';
import 'package:http/http.dart' as http;
import 'package:web/web.dart' as web;

import 'transport.dart';

ApiTransport createTransport() => WebTransport();

class WebTransport implements ApiTransport {
  final _client = BrowserClient()..withCredentials = true;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    final request = http.Request(method, uri);
    _applyHeaders(request);
    if (body != null) request.body = jsonEncode(body);
    final response = await http.Response.fromStream(
      await _client.send(request),
    );
    return TransportResponse(response.statusCode, response.body);
  }

  void _applyHeaders(http.BaseRequest request) {
    final csrf = web.document.cookie
        .split(';')
        .map((s) => s.trim())
        .where((s) => s.startsWith('jwh_csrf='))
        .firstOrNull;
    request.headers['Content-Type'] = 'application/json';
    if (csrf != null) {
      request.headers['X-CSRF-Token'] = Uri.decodeComponent(
        csrf.substring('jwh_csrf='.length),
      );
    }
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) async* {
    final headers = web.Headers();
    headers.set('Content-Type', 'application/json');
    final csrf = web.document.cookie
        .split(';')
        .map((s) => s.trim())
        .where((s) => s.startsWith('jwh_csrf='))
        .firstOrNull;
    if (csrf != null) {
      headers.set(
        'X-CSRF-Token',
        Uri.decodeComponent(csrf.substring('jwh_csrf='.length)),
      );
    }
    final init = web.RequestInit()
      ..method = method
      ..headers = headers
      ..credentials = 'include';
    if (body != null) init.body = jsonEncode(body).toJS;
    final response = await web.window.fetch(uri.toString().toJS, init).toDart;
    if (!response.ok) {
      throw Exception('HTTP ${response.status}');
    }
    final stream = response.body;
    if (stream == null) return;
    final reader = stream.getReader() as web.ReadableStreamDefaultReader;
    var buffer = '';
    var completed = false;
    try {
      while (true) {
        final result = await reader.read().toDart;
        if (result.done) break;
        final value = (result.value as JSUint8Array?)?.toDart;
        if (value == null) continue;
        buffer += utf8.decode(value, allowMalformed: true);
        while (true) {
          final index = buffer.indexOf('\n');
          if (index < 0) break;
          final line = buffer.substring(0, index).trimRight();
          buffer = buffer.substring(index + 1);
          if (line.isNotEmpty) yield line;
        }
      }
      final tail = buffer.trim();
      if (tail.isNotEmpty) yield tail;
      completed = true;
    } finally {
      // 提前取消订阅（用户中断）时主动关闭底层流。
      if (!completed) {
        try {
          await reader.cancel().toDart;
        } catch (_) {}
      }
    }
  }

  @override
  Future<void> clear() async {}
  @override
  void close() => _client.close();
}
