import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import '../../shared/ui/watch_layout.dart';
import 'capture_platform.dart';

/// Settings only. Recordings are attached to ordinary planning tasks.
class LifeCapturePage extends StatefulWidget {
  const LifeCapturePage({
    required this.api,
    required this.userId,
    this.platform,
    super.key,
  });
  final ApiClient api;
  final String userId;
  final CapturePlatform? platform;
  @override
  State<LifeCapturePage> createState() => _LifeCapturePageState();
}

class _LifeCapturePageState extends State<LifeCapturePage> {
  late final _local =
      widget.platform ??
      CapturePlatform.forAccount(widget.api.baseUrl, widget.userId);
  CaptureStatus _state = const CaptureStatus();
  CaptureServerStatus? _server;
  Timer? _timer;
  bool _busy = false, _polling = false;
  int _count = 0;
  String? _error;
  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(const Duration(seconds: 2), (_) => _load());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    if (_polling) return;
    _polling = true;
    try {
      final state = await _local.status();
      final clips = await _local.clips();
      final server = CaptureServerStatus.fromJson(
        await widget.api.object('/integrations/life-capture/status'),
      );
      if (mounted) {
        setState(() {
          _state = state;
          _server = server;
          _count = clips.length;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      _polling = false;
    }
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        await _load();
      }
    }
  }

  Future<bool> _confirm(String title, String body, String action) async {
    final watch = WatchLayout.of(context);
    return await showDialog<bool>(
          context: context,
          builder: (context) => watch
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
                      OutlinedButton(
                        onPressed: () => Navigator.pop(context, false),
                        child: const Text('取消'),
                      ),
                      const SizedBox(height: 8),
                      FilledButton(
                        onPressed: () => Navigator.pop(context, true),
                        child: Text(action),
                      ),
                    ],
                  ),
                )
              : AlertDialog(
                  title: Text(title),
                  scrollable: true,
                  content: Text(body),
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
                ),
        ) ==
        true;
  }

  Future<void> _start() async {
    final yes = await _confirm(
      '开启录音？',
      '将申请麦克风、心率与通知权限。开启后持续捕捉，直到你暂停、退出账号或系统停止；录音状态持续显示。\n\n'
          '内存保留最近30秒，持续心率变化时再截取后15秒；只作片段线索，不判断重要性或健康异常。运动时减少触发。\n\n'
          '片段加密留在本机，最长24小时、最多24段，超出后自动删除。每段确认后才上传转写。录音可能包含周围人的声音，请在合适场合使用。\n\n'
          '新系统没有后台心率权限时，退到后台会暂停。',
      '确认开启',
    );
    if (yes && mounted) await _run(_local.start);
  }

  Future<void> _demo() => _run(() async {
    _local.loadDemo();
    if (mounted) notify(context, '模拟录音已准备，请返回计划查看');
  });
  @override
  Widget build(BuildContext context) {
    final watch = WatchLayout.of(context);
    return Scaffold(
      appBar: AppBar(
        title: const Text('录音设置'),
        leadingWidth: watch ? 48 : null,
        titleSpacing: watch ? 0 : null,
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 680),
          child: ListView(
            padding: EdgeInsets.all(watch ? 10 : 20),
            children: [
              Surface(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _state.active ? '录音中' : '录音已暂停',
                      style: const TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 8),
                    const Text('捕捉到的录音直接显示在「计划」待办中，可播放或转写。'),
                    const SizedBox(height: 8),
                    Text(
                      _state.native ? _state.message : '网页演示不读取麦克风或心率。',
                      style: const TextStyle(color: muted),
                    ),
                    if (_state.bpm != null)
                      Text('当前心率 ${_state.bpm!.round()} 次/分'),
                    const SizedBox(height: 12),
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: _busy
                            ? null
                            : _state.active
                            ? () => _run(_local.stop)
                            : _state.supported
                            ? _start
                            : null,
                        child: Text(_state.active ? '暂停录音' : '开启录音'),
                      ),
                    ),
                    const SizedBox(height: 8),
                    const Text(
                      '音频在本机加密保留最长24小时，最多24段。每段确认后才上传转写。',
                      style: TextStyle(fontSize: 12, color: muted),
                    ),
                  ],
                ),
              ),
              if (_busy) const LinearProgressIndicator(),
              if (_error != null) ErrorNotice(_error!),
              if (_server?.demo_mode == true) ...[
                const SizedBox(height: 12),
                OutlinedButton(
                  onPressed: _busy ? null : _demo,
                  child: const Text('添加模拟录音待办'),
                ),
                const Text(
                  '演示专用：英文合成语音，心率与转写均为模拟样例。',
                  style: TextStyle(fontSize: 12, color: muted),
                ),
              ],
              if (_count > 0) ...[
                const SizedBox(height: 16),
                TextButton(
                  onPressed: _busy
                      ? null
                      : () async {
                          if (await _confirm(
                                '清除本机录音？',
                                '删除本机音频，已创建的待办及转写文字保留。',
                                '清除',
                              ) &&
                              mounted) {
                            await _run(() async {
                              for (final clip in await _local.clips()) {
                                await _local.delete(clip);
                              }
                            });
                          }
                        },
                  child: const Text('清除本机录音'),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
