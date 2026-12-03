import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/watch_layout.dart';
import 'capture_platform.dart';
import 'recording_demo.dart' show localRecordingDemoProcessor;

Future<LifeRecord?> confirmClipUpload(
  BuildContext context,
  ApiClient api,
  CapturePlatform local,
  LocalClip clip,
  CaptureServerStatus server, {
  bool generatePlan = false,
  VoidCallback? onConfirmed,
}) async {
  final destination = api.baseUrl;
  final watch = WatchLayout.of(context);
  final localDemo =
      clip.simulated && server.processor == localRecordingDemoProcessor;
  final title = clip.simulated ? '确认模拟转写？' : '确认上传这段音频？';
  final body = localDemo
      ? '这是本机合成语音样例。确认后显示固定模拟文字，不读取麦克风，不上传音频，也不调用转写接口。'
      : '${clip.simulated ? "模拟录音（英文合成语音），不会读取麦克风。" : "仅上传这段${clip.duration.round()}秒音频。"}\n\n'
            '接收服务器：$destination\n转写处理：${clip.simulated ? "演示模式固定样例文字" : server.processor}\n\n'
            '${Uri.parse(destination).scheme == "http" ? "当前连接为 HTTP，传输未加密。\n\n" : ""}'
            '原音频仍留在本机，后端不落盘保存音频。${generatePlan ? "转写后会根据文字中的行动生成待办。" : "文字会显示在对应待办中，请核对转写内容。"}';
  final action = generatePlan
      ? '确认转写并生成计划'
      : clip.simulated
      ? '确认模拟转写'
      : '确认上传转写';
  final yes = localDemo
      ? true
      : await showDialog<bool>(
          context: context,
          builder: (context) {
            final buttons = [
              OutlinedButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('取消'),
              ),
              const SizedBox(height: 8),
              FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: Text(action),
              ),
            ];
            return watch
                ? Dialog(
                    insetPadding: const EdgeInsets.all(6),
                    child: ListView(
                      shrinkWrap: true,
                      padding: const EdgeInsets.all(12),
                      children: [
                        Text(
                          title,
                          style: const TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        const SizedBox(height: 12),
                        Text(body),
                        const SizedBox(height: 12),
                        ...buttons,
                      ],
                    ),
                  )
                : AlertDialog(
                    title: Text(title),
                    content: SingleChildScrollView(child: Text(body)),
                    actions: [
                      TextButton(
                        onPressed: () => Navigator.pop(context, false),
                        child: const Text('取消'),
                      ),
                      FilledButton(
                        onPressed: () => Navigator.pop(context, true),
                        child: Text(action),
                      ),
                    ],
                  );
          },
        );
  if (yes != true || !context.mounted || api.baseUrl != destination) {
    return null;
  }
  onConfirmed?.call();
  final bytes = localDemo ? <int>[] : await local.audio(clip);
  late LifeRecord record;
  try {
    // Reading the encrypted file may wait behind another native operation.
    // Approval belongs to the original screen/account and receiving server.
    if (!context.mounted || api.baseUrl != destination) return null;
    record = LifeRecord.fromJson(
      await api.object(
        '/integrations/life-capture/transcribe',
        method: 'POST',
        body: LifeClipInput(
          clip_id: clip.id,
          occurred_at: clip.occurredAt,
          duration_seconds: clip.duration,
          baseline_bpm: clip.baseline,
          peak_bpm: clip.peak,
          audio_base64: base64Encode(bytes),
          upload_confirmed: true,
          data_origin: clip.origin,
        ).toJson(),
      ),
    );
  } finally {
    bytes.fillRange(0, bytes.length, 0);
  }
  try {
    await local.mark(clip, record.id);
  } catch (_) {
    // The server result is already committed; an expired local file must not
    // turn successful transcription into a failure or require another upload.
    clip.serverId = record.id;
  }
  return record;
}
