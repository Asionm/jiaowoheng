abstract class ApiTransport {
  Future<TransportResponse> send(String method, Uri uri, Object? body);

  /// 逐行读取 POST 响应体（NDJSON 流式端点用）。
  /// 默认不支持流式，抛错后调用方可回退一次性请求。
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      throw UnsupportedError('transport does not support streaming');

  Future<void> clear();
  void close();
}

class TransportResponse {
  const TransportResponse(this.status, this.body);
  final int status;
  final String body;
}
