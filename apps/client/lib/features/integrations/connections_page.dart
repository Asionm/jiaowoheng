import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';

class ConnectionsPage extends StatefulWidget {
  const ConnectionsPage({required this.api, super.key});
  final ApiClient api;
  @override
  State<ConnectionsPage> createState() => _ConnectionsPageState();
}

class _ConnectionsPageState extends State<ConnectionsPage> {
  ConnectionStatus? _status;
  List<DeviceRecord> _records = [];
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final status = ConnectionStatus.fromJson(
        await widget.api.object('/integrations/connections'),
      );
      final records = (await widget.api.list('/integrations/device-records'))
          .map((v) => DeviceRecord.fromJson(v as Map<String, dynamic>))
          .toList();
      if (mounted) {
        setState(() {
          _status = status;
          _records = records;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _operate(String action) async {
    if (action == 'clear') {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (_) => AlertDialog(
          title: const Text('清除设备导入记录？'),
          content: const Text('将清除当前账号的 OPPO 模拟记录及对应时间线。'),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('取消'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('确认清除'),
            ),
          ],
        ),
      );
      if (confirmed != true) return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      switch (action) {
        case 'sync':
          await widget.api.object('/integrations/demo/sync', method: 'POST');
        case 'pause':
          await widget.api.object(
            '/integrations/connections/oppo_demo',
            method: 'PATCH',
            body: {'paused': !(_status?.paused ?? false)},
          );
        case 'clear':
          await widget.api.object(
            '/integrations/connections/oppo_demo/records',
            method: 'DELETE',
          );
      }
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('数据连接')),
    body: Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 800),
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Surface(
              color: mint,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.watch_outlined, color: forest, size: 32),
                  const SizedBox(height: 12),
                  const Text(
                    'OPPO 模拟设备',
                    style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 8),
                  const Text('演示数据 · 每日步数、睡眠和运动时长'),
                  const SizedBox(height: 12),
                  Text(
                    _status?.paused == true
                        ? '同步已暂停'
                        : _status?.status == 'connected'
                        ? '模拟同步已启用'
                        : '等待启用模拟同步',
                  ),
                  if (_status?.last_synced_at != null)
                    Text(
                      '最近同步 ${_status!.last_synced_at}',
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                  const SizedBox(height: 16),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      FilledButton(
                        onPressed: _busy ? null : () => _operate('sync'),
                        child: Text(_busy ? '处理中…' : '同步演示记录'),
                      ),
                      OutlinedButton(
                        onPressed: _busy ? null : () => _operate('pause'),
                        child: Text(_status?.paused == true ? '恢复同步' : '暂停同步'),
                      ),
                      TextButton(
                        onPressed: _busy ? null : () => _operate('clear'),
                        child: const Text('清除导入记录'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            if (_error != null) ErrorNotice(_error!, retry: _load),
            const SectionHeading('设备记录'),
            if (_records.isEmpty) const Text('尚无导入记录，可启用上方模拟同步。'),
            for (final record in _records)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: Surface(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        record.day,
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        '${record.steps} 步 · 睡眠 ${record.sleep_hours} 小时 · 运动 ${record.exercise_minutes} 分钟',
                      ),
                      const Text(
                        'OPPO 模拟数据',
                        style: TextStyle(color: muted, fontSize: 12),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    ),
  );
}
