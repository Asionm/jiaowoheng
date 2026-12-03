import 'dart:convert';

import '../../shared/api/contracts.dart';
import 'demo_storage.dart' if (dart.library.js_interop) 'demo_storage_web.dart';

/// Synthetic state shared by the existing todo preview and home fragment card.
class RecordingDemoData {
  RecordingDemoData({String sample = 'default'})
    : key =
          'jwh-recording-preview-v1-${sample.length <= 120 ? sample : "default"}';
  final String key;

  Map<String, dynamic> read() {
    final saved = readDemo(key);
    if (saved != null) {
      try {
        return jsonDecode(saved) as Map<String, dynamic>;
      } catch (_) {
        // Discard only a malformed synthetic fixture, never account data.
      }
    }
    final at = DateTime.now()
        .toUtc()
        .subtract(const Duration(minutes: 12))
        .toIso8601String();
    final state = <String, dynamic>{
      'generated_at': DateTime.now()
          .toUtc()
          .subtract(const Duration(minutes: 2))
          .toIso8601String(),
      'tasks': [
        Task(
          id: 'demo-recording-task',
          title: '【模拟】录音待办',
          due_at: null,
          estimated_minutes: null,
          status: 'pending',
          important: false,
          list_id: null,
          recurrence: null,
          version: 1,
          created_at: at,
        ).toJson(),
      ],
      'attachment': RecordingTask(
        clip_id: 'demo-recording-clip',
        occurred_at: at,
        duration_seconds: 4.04,
        baseline_bpm: 72,
        peak_bpm: 105,
        data_origin: 'simulated',
        task_id: 'demo-recording-task',
        record: null,
      ).toJson(),
    };
    writeDemo(key, jsonEncode(state));
    return state;
  }

  void save(Map<String, dynamic> state) => writeDemo(key, jsonEncode(state));

  RecordingTask get recording =>
      RecordingTask.fromJson(read()['attachment'] as Map<String, dynamic>);

  DateTime get generatedAt {
    final state = read();
    return DateTime.parse(
      state['generated_at'] as String? ??
          (state['attachment'] as Map)['occurred_at'] as String,
    );
  }

  LifeRecord transcribe() {
    final state = read();
    final attachment = state['attachment'] as Map<String, dynamic>;
    attachment['record'] ??= LifeRecord(
      id: 'demo-transcript',
      clip_id: attachment['clip_id'] as String,
      occurred_at: attachment['occurred_at'] as String,
      duration_seconds: 4.04,
      baseline_bpm: 72,
      peak_bpm: 105,
      transcript: '【模拟转写】今天先完成英语复习，再整理阅读笔记。',
      data_origin: 'simulated',
      review_status: 'pending',
      version: 1,
      created_at: DateTime.now().toUtc().toIso8601String(),
      plan: null,
    ).toJson();
    save(state);
    return LifeRecord.fromJson(attachment['record'] as Map<String, dynamic>);
  }
}
