import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'transport.dart';
import 'transport_native.dart'
    if (dart.library.js_interop) 'transport_web.dart';
export 'contracts.dart';

class ApiException implements Exception {
  const ApiException(this.message, [this.status]);
  final String message;
  final int? status;
  @override
  String toString() => message;
}

/// 流式端点的单条事件（NDJSON：{"event": "...", ...}）。
class AgentStreamEvent {
  const AgentStreamEvent(this.event, this.data);
  final String event;
  final Map<String, dynamic> data;
}

/// 默认后端地址：本地部署入口，明文 HTTP，暂无证书；部署真实后端时用 --dart-define=API_BASE_URL 覆盖。
/// Android 侧的明文白名单见 android/app/src/main/res/xml/network_security_config.xml，两处必须一致。
const productionApiOrigin = 'http://localhost:5174';

/// 正式包里唯一允许明文的来源，其余地址仍要求 HTTPS。
const cleartextApiOrigins = {productionApiOrigin};

/// 校验后端来源：Web 使用同源，调试包允许任意明文，正式包要求 HTTPS 或白名单内的生产地址。
@visibleForTesting
void validateApiOrigin(Uri base, {bool? allowCleartext}) {
  final isInsecureAllowed = allowCleartext ?? (kDebugMode || kIsWeb);
  if (!base.hasAuthority ||
      !['http', 'https'].contains(base.scheme) ||
      (!isInsecureAllowed &&
          base.scheme != 'https' &&
          !cleartextApiOrigins.contains(base.origin))) {
    throw const ApiException('服务器地址无效，正式版本需要 HTTPS。');
  }
}

class ApiClient {
  ApiClient({ApiTransport? transport, String? baseUrl})
    : _transport = transport ?? createTransport(),
      baseUrl =
          baseUrl ??
          (kIsWeb
              ? Uri.base.origin
              : const String.fromEnvironment(
                  'API_BASE_URL',
                  defaultValue: productionApiOrigin,
                ));
  final ApiTransport _transport;
  String baseUrl;
  VoidCallback? onUnauthorized;
  Future<void> initialize() async {
    if (!kIsWeb && kDebugMode) {
      baseUrl =
          await const FlutterSecureStorage().read(key: 'api_server') ?? baseUrl;
    }
  }

  Future<void> configureServer(String value) async {
    final uri = Uri.tryParse(value);
    if (uri == null ||
        !uri.hasAuthority ||
        !['http', 'https'].contains(uri.scheme) ||
        uri.userInfo.isNotEmpty ||
        uri.path.isNotEmpty && uri.path != '/') {
      throw const ApiException('请输入有效的服务器地址，例如 http://192.168.1.2:5174');
    }
    baseUrl = uri.origin;
    if (!kIsWeb && kDebugMode) {
      await const FlutterSecureStorage().write(
        key: 'api_server',
        value: baseUrl,
      );
    }
  }

  Future<dynamic> request(
    String path, {
    String method = 'GET',
    Object? body,
    Duration timeout = const Duration(seconds: 30),
  }) async {
    final base = Uri.parse(baseUrl);
    validateApiOrigin(base);
    try {
      final response = await _transport
          .send(method, base.resolve('/api/v1$path'), body)
          .timeout(timeout);
      dynamic data;
      if (response.status == 204 || response.body.isEmpty) {
        // 204 没有正文，按“成功但无返回体”处理，不能当成响应异常。
        data = null;
      } else {
        try {
          data = jsonDecode(response.body);
        } on FormatException {
          throw ApiException('服务器响应异常，请稍后重试。', response.status);
        }
      }
      if (response.status < 200 || response.status >= 300) {
        if (response.status == 401 && path != '/session') {
          await _transport.clear();
          onUnauthorized?.call();
        }
        throw ApiException(
          data is Map
              ? (data['error']?['message'] as String? ?? '请求失败，请稍后重试。')
              : '请求失败，请稍后重试。',
          response.status,
        );
      }
      return data;
    } on ApiException {
      rethrow;
    } on TimeoutException {
      throw const ApiException('连接超时，请检查网络后重试。');
    } catch (_) {
      throw const ApiException('无法连接服务器，请检查网络或服务器地址。');
    }
  }

  Future<Map<String, dynamic>> object(
    String path, {
    String method = 'GET',
    Object? body,
    Duration? timeout,
  }) async => Map<String, dynamic>.from(
    await request(
      path,
      method: method,
      body: body,
      timeout: timeout ?? const Duration(seconds: 30),
    ) as Map,
  );

  /// 流式 POST：逐条产出服务端 NDJSON 事件（meta/delta/done/stopped/error）。
  Stream<AgentStreamEvent> streamEvents(
    String path, {
    Object? body,
    Duration timeout = const Duration(minutes: 5),
  }) async* {
    final base = Uri.parse(baseUrl);
    validateApiOrigin(base);
    try {
      await for (final line
          in _transport
              .streamLines('POST', base.resolve('/api/v1$path'), body)
              .timeout(timeout)) {
        if (line.isEmpty) continue;
        try {
          final decoded = jsonDecode(line);
          if (decoded is Map && decoded['event'] is String) {
            yield AgentStreamEvent(
              decoded['event'] as String,
              Map<String, dynamic>.from(decoded),
            );
          }
        } on FormatException {
          continue;
        }
      }
    } on ApiException {
      rethrow;
    } on TimeoutException {
      throw const ApiException('连接超时，请检查网络后重试。');
    } on UnsupportedError {
      rethrow;
    } catch (_) {
      throw const ApiException('无法连接服务器，请检查网络或服务器地址。');
    }
  }

  Future<List<dynamic>> list(
    String path, {
    String method = 'GET',
    Object? body,
  }) async => (await request(path, method: method, body: body)) as List;
  Future<void> clearSession() => _transport.clear();
  void close() => _transport.close();
}
