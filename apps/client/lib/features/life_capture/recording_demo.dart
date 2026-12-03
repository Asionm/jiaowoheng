import 'dart:convert';

import '../../shared/api/contracts.dart';
import '../../shared/api/transport.dart';
import 'recording_demo_data.dart';

const localRecordingDemoProcessor = '本机模拟演示（不上传音频）';

/// Opt-in preview fixtures. Recording and planning data never reach a server.
/// Other features keep their existing transport and real navigation.
class RecordingDemoTransport extends ApiTransport {
  RecordingDemoTransport(this.live, {String sample = 'default'})
    : data = RecordingDemoData(sample: sample);
  final ApiTransport live;
  final RecordingDemoData data;

  TransportResponse _ok(Object? value) =>
      TransportResponse(200, jsonEncode(value));
  TransportResponse _unsupported() => TransportResponse(
    409,
    jsonEncode({
      'error': {'message': '当前为本机录音模拟演示，此操作请在正常入口使用。'},
    }),
  );

  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    final path = uri.path.replaceFirst('/api/v1', '');
    if (!path.startsWith('/planning/') &&
        !path.startsWith('/integrations/life-capture/')) {
      return live.send(method, uri, body);
    }
    final state = this.data.read();
    final tasks = (state['tasks'] as List).cast<Map<String, dynamic>>();
    final attachment = state['attachment'] as Map<String, dynamic>;
    final data = body is Map
        ? Map<String, dynamic>.from(body)
        : <String, dynamic>{};
    if (method == 'GET') {
      if (path == '/integrations/life-capture/status') {
        return _ok(
          CaptureServerStatus(
            transcription_ready: false,
            demo_mode: true,
            processor: localRecordingDemoProcessor,
          ).toJson(),
        );
      }
      if (path == '/integrations/life-capture/tasks') return _ok([attachment]);
      if (path == '/planning/tasks') {
        final query = uri.queryParameters;
        final rows = tasks
            .where(
              (t) =>
                  (query['status'] == null || t['status'] == query['status']) &&
                  (query['due_from'] == null && query['due_to'] == null ||
                      t['due_at'] != null),
            )
            .toList();
        return _ok(
          rows
              .skip(int.tryParse(query['offset'] ?? '') ?? 0)
              .take(int.tryParse(query['limit'] ?? '') ?? 50)
              .toList(),
        );
      }
      if (path == '/planning/summary') {
        final pending = tasks.where((t) => t['status'] == 'pending');
        return _ok(
          PlanningSummary(
            date: DateTime.now().toIso8601String().substring(0, 10),
            timezone: 'Asia/Shanghai',
            open_today: 0,
            overdue: 0,
            important_open: pending.where((t) => t['important'] == true).length,
            unscheduled: pending.where((t) => t['due_at'] == null).length,
          ).toJson(),
        );
      }
      if (path == '/planning/lists' ||
          path == '/planning/focus' ||
          path == '/planning/suggestions' ||
          path.endsWith('/steps')) {
        return _ok([]);
      }
      final id = path.split('/').last;
      for (final task in tasks) {
        if (task['id'] == id) return _ok(task);
      }
    }
    if (method == 'PATCH' && path.startsWith('/planning/tasks/')) {
      for (final task in tasks) {
        if (path == '/planning/tasks/${task['id']}') {
          if (data['version'] != task['version']) return _unsupported();
          for (final field in [
            'title',
            'status',
            'important',
            'due_at',
            'estimated_minutes',
          ]) {
            if (data.containsKey(field)) task[field] = data[field];
          }
          task['version'] = (task['version'] as int) + 1;
          this.data.save(state);
          return _ok(task);
        }
      }
    }
    if (method == 'POST' &&
        path == '/integrations/life-capture/transcribe' &&
        data['clip_id'] == attachment['clip_id'] &&
        data['data_origin'] == 'simulated' &&
        data['upload_confirmed'] == true) {
      return _ok(this.data.transcribe().toJson());
    }
    return _unsupported();
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      live.streamLines(method, uri, body);
  @override
  Future<void> clear() => live.clear();
  @override
  void close() => live.close();
}
