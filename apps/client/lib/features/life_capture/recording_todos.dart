import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:timezone/timezone.dart' as tz;

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'capture_actions.dart';
import 'capture_platform.dart';
import 'recording_note.dart';

/// Registers clip metadata as regular tasks; reading or uploading audio requires a separate action.
class RecordingTodoStore extends ChangeNotifier with WidgetsBindingObserver {
  RecordingTodoStore({
    required this.api,
    required String userId,
    this.onTasksChanged,
    this.onTasksRegistered,
    CapturePlatform? platform,
  }) : capture = platform ?? CapturePlatform.forAccount(api.baseUrl, userId);
  final ApiClient api;
  final CapturePlatform capture;
  final VoidCallback? onTasksChanged;
  final VoidCallback? onTasksRegistered;
  final attachments = <String, RecordingTask>{};
  List<LocalClip> clips = [];
  CaptureServerStatus? server;
  Timer? _timer;
  DateTime? _lastRemote;
  bool active = true, _foreground = true, _closed = false;
  bool _refreshQueued = false;
  Future<void>? _refreshing;
  int _revision = 0;
  String? error;

  void start() {
    WidgetsBinding.instance.addObserver(this);
    refresh();
    _timer = Timer.periodic(const Duration(seconds: 2), (_) => refresh());
  }

  void setActive(bool value) {
    final resumed = !active && value;
    active = value;
    if (resumed) refresh(force: true);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    if (_foreground) refresh(force: true);
  }

  Future<void> refresh({bool force = false}) {
    if (!active || !_foreground || _closed) return Future.value();
    if (_refreshing != null) {
      if (force) _refreshQueued = true;
      return _refreshing!;
    }
    final completion = Completer<void>();
    _refreshing = completion.future;
    unawaited(_drainRefresh(force, completion));
    return completion.future;
  }

  Future<void> _drainRefresh(bool force, Completer<void> completion) async {
    try {
      do {
        _refreshQueued = false;
        await _read(force: force);
        force = _refreshQueued;
      } while (_refreshQueued && active && _foreground && !_closed);
    } finally {
      _refreshing = null;
      completion.complete();
    }
  }

  Future<void> _read({required bool force}) async {
    var tasksChanged = false;
    var registeredLocally = false;
    try {
      clips = await capture.clips();
      if (_closed) return;
      if (force ||
          _lastRemote == null ||
          DateTime.now().difference(_lastRemote!).inSeconds >= 15) {
        final revision = _revision;
        final status = CaptureServerStatus.fromJson(
          await api.object('/integrations/life-capture/status'),
        );
        final rows = await api.list('/integrations/life-capture/tasks');
        if (_closed) return;
        final snapshot = Map.fromEntries(
          rows.map((row) {
            final a = RecordingTask.fromJson(row as Map<String, dynamic>);
            return MapEntry(a.task_id, a);
          }),
        );
        if (revision != _revision) {
          // A successful transcription is newer than this response.
          _refreshQueued = true;
        } else {
          tasksChanged = snapshot.keys.any(
            (id) => !attachments.containsKey(id),
          );
          attachments
            ..clear()
            ..addAll(snapshot);
          server = status;
          _lastRemote = DateTime.now();
        }
      }
      for (final clip in clips) {
        if (_closed || !active) return;
        if (attachments.values.any((a) => a.clip_id == clip.id)) continue;
        final a = RecordingTask.fromJson(
          await api.object(
            '/integrations/life-capture/tasks',
            method: 'POST',
            body: RecordingTaskInput(
              clip_id: clip.id,
              occurred_at: clip.occurredAt,
              duration_seconds: clip.duration,
              baseline_bpm: clip.baseline,
              peak_bpm: clip.peak,
              data_origin: clip.origin,
            ).toJson(),
          ),
        );
        if (_closed) return;
        attachments[a.task_id] = a;
        tasksChanged = true;
        registeredLocally = true;
      }
      error = null;
    } catch (e) {
      error = clips.isEmpty ? null : '录音待办暂未同步：$e';
    } finally {
      if (!_closed) {
        notifyListeners();
        if (registeredLocally) onTasksRegistered?.call();
        // Earlier successful registrations still need to appear if a later one failed.
        if (tasksChanged) onTasksChanged?.call();
      }
    }
  }

  LocalClip? localClip(String id) {
    for (final clip in clips) {
      if (clip.id == id) return clip;
    }
    // The bundled synthetic asset is public in every demo frame, unlike real private audio.
    for (final a in attachments.values) {
      if (a.clip_id == id && a.data_origin == 'simulated') {
        return LocalClip(
          id: a.clip_id,
          occurredAt: a.occurred_at,
          duration: a.duration_seconds,
          baseline: a.baseline_bpm,
          peak: a.peak_bpm,
          origin: a.data_origin,
        );
      }
    }
    return null;
  }

  Future<String?> transcribe(BuildContext context, RecordingTask a) async {
    final clip = localClip(a.clip_id);
    if (clip == null || server == null) return null;
    final record = await confirmClipUpload(
      context,
      api,
      capture,
      clip,
      server!,
    );
    if (record == null || _closed) return null;
    _revision++;
    attachments[a.task_id] = RecordingTask.fromJson({
      ...a.toJson(),
      'record': record.toJson(),
    });
    notifyListeners();
    if (_refreshing != null) _refreshQueued = true;
    return record.transcript;
  }

  @override
  void dispose() {
    _closed = true;
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}

class RecordingTodoAttachment extends StatelessWidget {
  const RecordingTodoAttachment({
    required this.store,
    required this.taskId,
    required this.timezone,
    this.active = true,
    super.key,
  });
  final RecordingTodoStore store;
  final String taskId, timezone;
  final bool active;
  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: store,
    builder: (context, _) {
      final a = store.attachments[taskId];
      if (a == null) return const SizedBox.shrink();
      final clip = store.localClip(a.clip_id);
      final at = tz.TZDateTime.from(
        DateTime.parse(a.occurred_at),
        tz.getLocation(timezone),
      );
      final canTranscribe =
          clip != null &&
          store.server != null &&
          (clip.simulated || store.server!.transcription_ready);
      return Padding(
        padding: const EdgeInsets.only(bottom: 12, left: 12, right: 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            RecordingNote(
              key: ValueKey(a.clip_id),
              capture: store.capture,
              clip: clip,
              duration: a.duration_seconds,
              simulated: a.data_origin == 'simulated',
              transcript: a.record?.transcript,
              active: active,
              onTranscribe: canTranscribe
                  ? () => store.transcribe(context, a)
                  : null,
            ),
            const SizedBox(height: 4),
            Text(
              '${at.month}/${at.day} ${at.hour.toString().padLeft(2, "0")}:${at.minute.toString().padLeft(2, "0")} · 心率 ${a.baseline_bpm.round()} → ${a.peak_bpm.round()} 次/分',
              style: const TextStyle(fontSize: 12, color: muted),
            ),
            if (a.record == null && !canTranscribe)
              Text(
                clip == null ? '请在保存录音的手表上转写。' : '转写服务未连接，录音保留在本机。',
                style: const TextStyle(fontSize: 12, color: muted),
              ),
          ],
        ),
      );
    },
  );
}
