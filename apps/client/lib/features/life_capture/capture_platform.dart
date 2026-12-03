import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:uuid/uuid.dart';

class CaptureStatus {
  const CaptureStatus({
    this.native = false,
    this.heartSensor = false,
    this.microphone = false,
    this.active = false,
    this.message = '尚未开启',
    this.bpm,
  });
  final bool native, heartSensor, microphone, active;
  final String message;
  final double? bpm;
  bool get supported => native && heartSensor && microphone;
  factory CaptureStatus.fromMap(Map<dynamic, dynamic> value) => CaptureStatus(
    native: value['native'] == true,
    heartSensor: value['heart_sensor'] == true,
    microphone: value['microphone'] == true,
    active: value['active'] == true,
    message: value['message'] as String? ?? '尚未开启',
    bpm: (value['bpm'] as num?)?.toDouble(),
  );
}

/// Local channel metadata, separate from the generated server contracts.
class LocalClip {
  LocalClip({
    required this.id,
    required this.occurredAt,
    required this.duration,
    required this.baseline,
    required this.peak,
    required this.origin,
    this.serverId,
    String? createdAt,
  }) : createdAt = createdAt ?? occurredAt;
  final String id, occurredAt, origin;
  final String createdAt;
  final double duration, baseline, peak;
  String? serverId;
  bool get simulated => origin == 'simulated';
  factory LocalClip.fromMap(Map<dynamic, dynamic> m) => LocalClip(
    id: m['id'] as String,
    occurredAt: m['occurred_at'] as String,
    duration: (m['duration_seconds'] as num).toDouble(),
    baseline: (m['baseline_bpm'] as num).toDouble(),
    peak: (m['peak_bpm'] as num).toDouble(),
    origin: m['data_origin'] as String,
    serverId: m['server_record_id'] as String?,
    createdAt: m['created_at'] as String?,
  );
}

class CapturePlatform {
  CapturePlatform(this.owner);
  factory CapturePlatform.forAccount(String origin, String userId) =>
      CapturePlatform('${Uri.parse(origin).origin}|$userId');
  static const _channel = MethodChannel('jiawoheng/life_capture');
  // Browser samples are session memory only; real audio is stored by Android's encrypted vault.
  static final _samples = <String, List<LocalClip>>{};
  final String owner;
  Future<T?> _invoke<T>(
    String method, [
    Map<String, Object?> args = const {},
  ]) => _channel.invokeMethod<T>(method, {'owner': owner, ...args});
  Future<CaptureStatus> status() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) {
      return const CaptureStatus();
    }
    try {
      return CaptureStatus.fromMap((await _invoke<Map>('status'))!);
    } on MissingPluginException {
      return const CaptureStatus();
    }
  }

  Future<void> start() =>
      _invoke<void>('start', {'explicit_consent': true, 'minutes': 0});
  Future<void> stop() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return;
    try {
      await _invoke<void>('stop');
    } on MissingPluginException {
      /* Unsupported host. */
    }
  }

  Future<List<LocalClip>> clips() async {
    final state = await status();
    final rows = state.native ? (await _invoke<List>('listClips') ?? []) : [];
    final cutoff = DateTime.now().toUtc().subtract(const Duration(hours: 24));
    final samples = _samples[owner] ??= [];
    samples.removeWhere((v) => DateTime.parse(v.occurredAt).isBefore(cutoff));
    return [...rows.map((v) => LocalClip.fromMap(v as Map)), ...samples]
      ..sort((a, b) => b.occurredAt.compareTo(a.occurredAt));
  }

  void loadDemo() {
    final rows = _samples[owner] ??= [];
    if (rows.length >= 24) rows.removeAt(0);
    rows.add(
      LocalClip(
        id: const Uuid().v4(),
        occurredAt: DateTime.now().toUtc().toIso8601String(),
        duration: 4.04,
        baseline: 72,
        peak: 105,
        origin: 'simulated',
      ),
    );
  }

  Future<Uint8List> audio(LocalClip clip) async {
    if (!clip.simulated) {
      return (await _invoke<Uint8List>('readClip', {'id': clip.id}))!;
    }
    final data = await rootBundle.load('assets/audio/recording_demo.wav');
    return Uint8List.fromList(
      data.buffer.asUint8List(data.offsetInBytes, data.lengthInBytes),
    );
  }

  Future<void> mark(LocalClip clip, String serverId) async {
    if (!clip.simulated) {
      await _invoke<void>('markUploaded', {
        'id': clip.id,
        'server_record_id': serverId,
      });
    }
    clip.serverId = serverId;
  }

  Future<void> delete(LocalClip clip) async {
    if (clip.simulated) {
      _samples[owner]?.removeWhere((v) => v.id == clip.id);
    } else {
      await _invoke<void>('deleteClip', {'id': clip.id});
    }
  }

  Future<void> play(LocalClip clip) => _invoke<void>('play', {'id': clip.id});
  Future<double> playbackPosition(LocalClip clip) async =>
      (await _invoke<num>('playbackPosition', {'id': clip.id}))?.toDouble() ??
      0;
  Future<void> stopClipPlayback(LocalClip clip) async =>
      _invoke<void>('stopPlayback', {'id': clip.id});
  Future<void> stopPlayback() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return;
    try {
      await _invoke<void>('stopPlayback');
    } on MissingPluginException {
      /* Unsupported host. */
    }
  }
}
