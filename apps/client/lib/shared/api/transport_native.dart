import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'transport.dart';

ApiTransport createTransport() => NativeTransport();

class NativeTransport implements ApiTransport {
  final _client = HttpClient()..connectionTimeout = const Duration(seconds: 15);
  final _storage = const FlutterSecureStorage();
  final Map<String, String> _cookies = {};
  String? _origin;

  Future<void> _loadCookies(Uri uri) async {
    final origin = uri.origin;
    if (_origin == origin) return;
    _cookies.clear();
    _origin = origin;
    final saved = await _storage.read(key: 'session:$origin');
    if (saved != null) {
      _cookies.addAll(Map<String, String>.from(jsonDecode(saved) as Map));
    }
  }

  Future<void> _saveCookies(HttpClientResponse response) async {
    for (final cookie in response.cookies) {
      if (cookie.name != 'jwh_session' && cookie.name != 'jwh_csrf') continue;
      if (cookie.value.isEmpty || cookie.maxAge == 0) {
        _cookies.remove(cookie.name);
      } else {
        _cookies[cookie.name] = cookie.value;
      }
    }
    if (_cookies.isEmpty) {
      if (_origin != null) await _storage.delete(key: 'session:$_origin');
    } else {
      await _storage.write(
        key: 'session:$_origin',
        value: jsonEncode(_cookies),
      );
    }
  }

  Future<HttpClientRequest> _open(String method, Uri uri, Object? body) async {
    await _loadCookies(uri);
    final request = await _client.openUrl(method, uri);
    request.followRedirects = false;
    request.headers.contentType = ContentType.json;
    for (final entry in _cookies.entries) {
      request.cookies.add(Cookie(entry.key, entry.value));
    }
    if (_cookies.containsKey('jwh_csrf')) {
      request.headers.set('X-CSRF-Token', _cookies['jwh_csrf']!);
    }
    if (body != null) request.write(jsonEncode(body));
    return request;
  }

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    final request = await _open(method, uri, body);
    final response = await request.close();
    await _saveCookies(response);
    return TransportResponse(
      response.statusCode,
      await utf8.decoder.bind(response).join(),
    );
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) async* {
    final request = await _open(method, uri, body);
    final response = await request.close();
    await _saveCookies(response);
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw Exception('HTTP ${response.statusCode}');
    }
    var buffer = '';
    await for (final piece in utf8.decoder.bind(response)) {
      buffer += piece;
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
  }

  @override
  Future<void> clear() async {
    _cookies.clear();
    if (_origin != null) await _storage.delete(key: 'session:$_origin');
  }

  @override
  void close() => _client.close(force: true);
}
