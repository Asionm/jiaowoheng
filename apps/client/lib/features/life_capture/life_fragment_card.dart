import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:material_ui/material_ui.dart';
import 'package:timezone/timezone.dart' as tz;

import '../../shared/ui/components.dart';
import 'capture_platform.dart';
import 'recording_demo_data.dart';
import 'recording_note.dart';

/// Home presentation of the same synthetic recording, without a new page or API.
class DemoLifeFragmentCard extends StatefulWidget {
  const DemoLifeFragmentCard({
    this.active = true,
    this.accountKey = 'preview',
    this.timezone = 'Asia/Shanghai',
    this.data,
    super.key,
  });
  final bool active;
  final String accountKey, timezone;
  final RecordingDemoData? data;
  @override
  State<DemoLifeFragmentCard> createState() => _DemoLifeFragmentCardState();
}

class _DemoLifeFragmentCardState extends State<DemoLifeFragmentCard> {
  late final _data = widget.data ?? RecordingDemoData(sample: _sample);
  late final _capture = CapturePlatform('home-demo-${widget.accountKey}');
  Timer? _clock;
  String get _sample =>
      kIsWeb && Uri.base.queryParameters['demo'] == 'recording'
      ? Uri.base.queryParameters['sample_id'] ?? 'default'
      : 'home-${widget.accountKey}';

  @override
  void initState() {
    super.initState();
    _clock = Timer.periodic(const Duration(minutes: 1), (_) {
      if (mounted && widget.active) setState(() {});
    });
  }

  @override
  void dispose() {
    _clock?.cancel();
    super.dispose();
  }

  String _age(DateTime at) {
    final minutes = DateTime.now().toUtc().difference(at).inMinutes;
    if (minutes < 1) return '刚刚生成';
    if (minutes < 60) return '$minutes 分钟前生成';
    if (minutes < 1440) return '${minutes ~/ 60} 小时前生成';
    return '${minutes ~/ 1440} 天前生成';
  }

  @override
  Widget build(BuildContext context) {
    final recording = _data.recording;
    final at = DateTime.parse(recording.occurred_at);
    DateTime local;
    try {
      local = tz.TZDateTime.from(at, tz.getLocation(widget.timezone));
    } catch (_) {
      local = at.toLocal();
    }
    final clock =
        '${local.hour.toString().padLeft(2, '0')}:${local.minute.toString().padLeft(2, '0')}';
    return Surface(
      padding: const EdgeInsets.all(22),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.graphic_eq_rounded, size: 20, color: forest),
              const SizedBox(width: 10),
              const Expanded(
                child: Text(
                  '生活碎片',
                  style: TextStyle(
                    fontSize: 14,
                    color: forest,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 4,
                ),
                decoration: BoxDecoration(
                  color: mint,
                  borderRadius: BorderRadius.circular(20),
                ),
                child: const Text(
                  '模拟',
                  style: TextStyle(fontSize: 12, color: forest),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          const Text(
            '你心跳突然加快，我已经帮你记录当时的录音。',
            style: TextStyle(
              fontSize: 23,
              height: 1.4,
              color: ink,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            _age(_data.generatedAt),
            style: const TextStyle(fontSize: 13, color: muted),
          ),
          const SizedBox(height: 18),
          Wrap(
            spacing: 16,
            runSpacing: 10,
            children: [
              _metadata(
                Icons.schedule_outlined,
                '${local.month}/${local.day} $clock',
              ),
              _metadata(
                Icons.favorite_border_rounded,
                '${recording.baseline_bpm.round()} → ${recording.peak_bpm.round()} 次/分',
              ),
            ],
          ),
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 12),
            child: Divider(height: 1, color: line),
          ),
          RecordingNote(
            capture: _capture,
            duration: recording.duration_seconds,
            simulated: true,
            active: widget.active,
            transcript: recording.record?.transcript,
            onTranscribe: () async {
              final result = _data.transcribe();
              if (mounted) setState(() {});
              return result.transcript;
            },
          ),
        ],
      ),
    );
  }

  Widget _metadata(IconData icon, String value) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Icon(icon, size: 16, color: muted),
      const SizedBox(width: 6),
      Flexible(
        child: Text(value, style: const TextStyle(fontSize: 13, color: muted)),
      ),
    ],
  );
}
