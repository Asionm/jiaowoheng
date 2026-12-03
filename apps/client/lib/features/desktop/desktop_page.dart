import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/dates.dart';
import '../../shared/ui/components.dart';
import 'assign_form.dart';
import 'desktop_api.dart';
import 'desktop_labels.dart';
import 'prompt_dialog.dart';
import 'task_detail_page.dart';
import 'task_actions.dart';

/// 「我的」里的信风入口：整屏打开，不动底部四个主导航。
Future<String?> openDesktopPage(
  BuildContext context,
  ApiClient api, {
  String timezone = 'Asia/Shanghai',
  String? todoId,
  String todoTitle = '',
}) => Navigator.of(context).push<String>(
  MaterialPageRoute(
    builder: (_) => DesktopPage(
      api: api,
      timezone: timezone,
      todoId: todoId,
      todoTitle: todoTitle,
    ),
  ),
);

class DesktopPage extends StatefulWidget {
  const DesktopPage({
    required this.api,
    required this.timezone,
    this.todoId,
    this.todoTitle = '',
    super.key,
  });
  final String? todoId;
  final String todoTitle;
  final ApiClient api;
  final String timezone;
  @override
  State<DesktopPage> createState() => _DesktopPageState();
}

class _DesktopPageState extends State<DesktopPage> {
  late final _api = DesktopApi(widget.api);
  List<DeviceInfo> _devices = [];
  List<TaskRun> _tasks = [];
  BridgeStatus? _status;
  bool _loading = true,
      _activeOnly = false,
      _showDevices = false,
      _more = false,
      _loadingMore = false;
  String _search = '';
  int _generation = 0;
  String? _error;
  Timer? _poller;
  // 吊销后设备就从列表里消失了，但历史任务还挂在它名下：把见过的名字记下来，
  // 任务行不至于退化成「未知设备」。
  final Map<String, String> _knownDeviceNames = {};

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poller?.cancel();
    super.dispose();
  }

  Future<void> _load({bool silent = false, bool presenceOnly = false}) async {
    _poller?.cancel();
    final generation = ++_generation;
    if (!silent) setState(() => _loading = true);
    try {
      final results = await Future.wait<dynamic>([
        _api.status(),
        _api.devices(),
        if (!presenceOnly)
          _api.tasks(
            state: _activeOnly ? 'active' : null,
            limit: 30,
            todoId: widget.todoId,
          ),
      ]);
      if (!mounted || generation != _generation) return;
      setState(() {
        _status = results[0] as BridgeStatus;
        _devices = results[1] as List<DeviceInfo>;
        if (!presenceOnly) {
          _tasks = results[2] as List<TaskRun>;
          _more = _tasks.length == 30;
        }
        for (final device in _devices) {
          _knownDeviceNames[device.id] = device.name;
        }
        _error = null;
      });
    } catch (e) {
      if (mounted && generation == _generation && !silent) {
        setState(() => _error = e.toString());
      }
    } finally {
      if (mounted && generation == _generation && !silent) {
        setState(() => _loading = false);
      }
      if (mounted && generation == _generation) {
        _poller = Timer(
          const Duration(seconds: 12),
          () => _load(
            silent: true,
            presenceOnly: !_tasks.any((t) => isActiveTask(t.state)),
          ),
        );
      }
    }
  }

  Future<void> _rename(DeviceInfo device) async {
    final value = await promptDialog(
      context,
      title: '重命名设备',
      labelText: '设备名',
      initialText: device.name,
    );
    if (value == null || value.isEmpty || !mounted) return;
    try {
      await _api.renameDevice(device.id, value);
      if (mounted) await _load();
    } catch (e) {
      if (mounted) notify(context, e.toString());
    }
  }

  Future<void> _revoke(DeviceInfo device) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('吊销这台设备？'),
        content: const Text(
          '令牌立即失效，未结束的任务标记为过期。'
          '想再连回来需要在电脑上重新登录。',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('先不'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('确认吊销'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await _api.revokeDevice(device.id);
      if (mounted) {
        notify(context, '已吊销 ${device.name}');
        await _load();
      }
    } catch (e) {
      if (mounted) notify(context, e.toString());
    }
  }

  Future<void> _openTask(TaskRun task) async {
    final discussion = await openTaskDetail(
      context,
      widget.api,
      taskId: task.id,
      title: task.title,
      timezone: widget.timezone,
    );
    if (!mounted) return;
    if (discussion != null) {
      Navigator.pop(context, discussion);
      return;
    }
    await _load(silent: true);
  }

  final _deleting = <String>{};

  Future<void> _deleteTask(TaskRun task) async {
    if (_deleting.contains(task.id)) return;
    if (!await confirmTaskDeletion(context, task.title) || !mounted) return;
    setState(() => _deleting.add(task.id));
    try {
      await _api.deleteTask(task.id);
      if (!mounted) return;
      ++_generation; // 删除前发起的轮询不能把已删记录带回来。
      setState(() => _tasks.removeWhere((t) => t.id == task.id));
      notify(context, '任务记录已删除，待办和电脑文件已保留');
      await _load(silent: true);
    } catch (e) {
      if (mounted) notify(context, e.toString());
    } finally {
      if (mounted) setState(() => _deleting.remove(task.id));
    }
  }

  Future<void> _assign() async {
    final created = await showDesktopAssignSheet(
      context,
      _api,
      devices: _devices,
      initialTitle: widget.todoTitle,
      initialPrompt: widget.todoId == null
          ? ''
          : '来自待办：${widget.todoTitle}\n\n请说明交付内容、验证方式和需要我确认的事项。',
      origin: widget.todoId == null ? 'manual' : 'todo',
      originRef: widget.todoId,
    );
    if (created != null && mounted) await _openTask(created);
  }

  Future<void> _loadMore() async {
    if (_loadingMore) return;
    final generation = _generation;
    setState(() => _loadingMore = true);
    try {
      final rows = await _api.tasks(
        state: _activeOnly ? 'active' : null,
        offset: _tasks.length,
        todoId: widget.todoId,
      );
      if (!mounted || generation != _generation) return;
      setState(() {
        final ids = _tasks.map((t) => t.id).toSet();
        _tasks.addAll(rows.where((t) => !ids.contains(t.id)));
        _more = rows.length == 30;
      });
    } catch (e) {
      if (mounted) notify(context, e.toString());
    } finally {
      if (mounted) setState(() => _loadingMore = false);
    }
  }

  List<TaskRun> get _visibleTasks => _tasks
      .where(
        (t) => '${t.title} ${t.result_summary}'.toLowerCase().contains(_search),
      )
      .toList(growable: false);

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: canvas,
    appBar: AppBar(
      title: Text(widget.todoId == null ? '任务工作台' : '待办的桌面执行'),
      backgroundColor: canvas,
      scrolledUnderElevation: 0,
    ),
    body: RefreshIndicator(
      onRefresh: () => _load(),
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1000),
          child: ListView(
            padding: const EdgeInsets.all(20),
            physics: const AlwaysScrollableScrollPhysics(),
            children: [
              const Text(
                '交给电脑，也能随时掌握',
                style: TextStyle(fontSize: 25, fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              Text(
                widget.todoId == null
                    ? '在这里查看进度、处理需要你决定的事，再验收每次交付。'
                    : widget.todoTitle,
                style: const TextStyle(color: muted, fontSize: 13, height: 1.7),
              ),
              const SizedBox(height: 20),
              SelectableText(
                '当前服务器：${widget.api.baseUrl}',
                style: const TextStyle(color: muted, fontSize: 12),
              ),
              const SizedBox(height: 12),
              _StatusBar(status: _status, loading: _loading),
              const SizedBox(height: 16),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  FilledButton.icon(
                    onPressed: _loading || !_devices.any((d) => d.online)
                        ? null
                        : _assign,
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('新建桌面任务'),
                  ),
                  Text(
                    '${_devices.where((d) => d.online).length} 台电脑在线',
                    style: const TextStyle(fontSize: 12, color: muted),
                  ),
                ],
              ),
              const SizedBox(height: 20),
              PageTabs(
                labels: const ['全部任务', '进行中', '设备'],
                selected: _showDevices
                    ? 2
                    : _activeOnly
                    ? 1
                    : 0,
                onSelected: (value) {
                  setState(() {
                    _showDevices = value == 2;
                    _activeOnly = value == 1;
                  });
                  _load();
                },
              ),
              if (_error != null) ErrorNotice(_error!, retry: () => _load()),
              if (_loading)
                const Padding(
                  padding: EdgeInsets.all(20),
                  child: Center(child: CircularProgressIndicator()),
                ),
              if (_showDevices) ...[
                const SectionHeading('已连接的电脑'),
                if (_devices.isEmpty && !_loading)
                  const EmptyState(
                    icon: Icons.desktop_windows_outlined,
                    title: '还没有配对的电脑',
                    message: '在电脑上打开「交我衡」并用同一个账号登录，这里就会出现这台设备。',
                  ),
                for (final device in _devices)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: _DeviceCard(
                      device: device,
                      timezone: widget.timezone,
                      onRename: () => _rename(device),
                      onRevoke: () => _revoke(device),
                      onAssign: device.online ? _assign : null,
                    ),
                  ),
              ] else ...[
                const SizedBox(height: 16),
                TextField(
                  decoration: const InputDecoration(
                    hintText: '搜索已加载任务的标题或结果',
                    prefixIcon: Icon(Icons.search),
                  ),
                  onChanged: (v) =>
                      setState(() => _search = v.trim().toLowerCase()),
                ),
                const SizedBox(height: 16),
                if (_tasks.isEmpty && !_loading)
                  EmptyState(
                    icon: Icons.assignment_outlined,
                    title: _activeOnly ? '当前没有进行中的任务' : '还没有桌面任务',
                    message: '从 Agent 整理需求后派单，或从待办里发起执行。完成的任务会保留报告与对话。',
                  ),
                if (_tasks.isNotEmpty && _visibleTasks.isEmpty && !_loading)
                  const EmptyState(
                    icon: Icons.search,
                    title: '没有匹配的任务',
                    message: '换个关键词试试，或加载更多任务后继续搜索。',
                  ),
                for (final task in _visibleTasks)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: _TaskTile(
                      task: task,
                      deviceName: _deviceName(task.device_id),
                      timezone: widget.timezone,
                      busy: _deleting.contains(task.id),
                      onDelete: () => _deleteTask(task),
                      onTap: () => _openTask(task),
                    ),
                  ),
                if (_more)
                  TextButton(
                    onPressed: _loadingMore ? null : _loadMore,
                    child: Text(_loadingMore ? '加载中…' : '加载更多任务'),
                  ),
                if (_devices.isEmpty && !_loading)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 20),
                    child: Text(
                      '先在电脑上打开交我衡桌面助手，用同一账号登录，即可接单。',
                      style: TextStyle(color: muted, height: 1.7),
                    ),
                  ),
              ],
              const SizedBox(height: 32),
            ],
          ),
        ),
      ),
    ),
  );

  String _deviceName(String deviceId) {
    for (final device in _devices) {
      if (device.id == deviceId) return device.name;
    }
    return _knownDeviceNames[deviceId] ?? '未知设备';
  }
}

class _StatusBar extends StatelessWidget {
  const _StatusBar({required this.status, required this.loading});
  final BridgeStatus? status;
  final bool loading;
  @override
  Widget build(BuildContext context) {
    final value = status;
    return Surface(
      child: Row(
        children: [
          for (final (label, count) in [
            ('设备', value?.devices ?? 0),
            ('在线', value?.online_devices ?? 0),
            ('进行中', value?.active_tasks ?? 0),
          ])
            Expanded(
              child: Column(
                children: [
                  Text(
                    loading && value == null ? '·' : '$count',
                    style: const TextStyle(
                      fontSize: 22,
                      fontWeight: FontWeight.w700,
                      color: ink,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    label,
                    style: const TextStyle(fontSize: 12, color: muted),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _DeviceCard extends StatelessWidget {
  const _DeviceCard({
    required this.device,
    required this.timezone,
    required this.onRename,
    required this.onRevoke,
    this.onAssign,
  });
  final DeviceInfo device;
  final String timezone;
  final VoidCallback onRename;
  final VoidCallback onRevoke;
  final VoidCallback? onAssign;
  @override
  Widget build(BuildContext context) {
    final policy = device.policy;
    final agents = device.agents;
    final seen = device.last_seen_at;
    final meta =
        '${device.platform} · 信风 ${device.connector_version}'
        '${seen == null ? '' : ' · 最近在线 ${clockLabel(seen, timezone)}'}';
    return Surface(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 9,
                height: 9,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: device.online ? forest : const Color(0xffd5ded4),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  device.name,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
              Text(
                deviceStateLabel(device.state),
                style: TextStyle(
                  fontSize: 12,
                  color: deviceStateColor(device.state),
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(meta, style: const TextStyle(fontSize: 12, color: muted)),
          if (agents.isNotEmpty) ...[
            const SizedBox(height: 10),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final agent in agents)
                  Chip(
                    labelStyle: TextStyle(
                      fontSize: 12,
                      color: agent.available ? forest : muted,
                    ),
                    backgroundColor: mint,
                    side: BorderSide(color: agent.available ? sage : line),
                    padding: EdgeInsets.zero,
                    visualDensity: VisualDensity.compact,
                    label: Text(agentChipLabel(agent)),
                  ),
              ],
            ),
          ],
          const SizedBox(height: 10),
          Text(
            policySummary(policy),
            style: const TextStyle(fontSize: 12, color: sage),
          ),
          const SizedBox(height: 12),
          // 已吊销的设备没有任何可做的动作：列表本不该再给到它，留个兜底免得点出 404。
          if (device.state != 'revoked')
            Wrap(
              spacing: 8,
              children: [
                FilledButton.tonalIcon(
                  onPressed: onAssign,
                  icon: const Icon(Icons.send_outlined, size: 18),
                  label: const Text('指派任务'),
                ),
                OutlinedButton(onPressed: onRename, child: const Text('重命名')),
                OutlinedButton(
                  onPressed: onRevoke,
                  child: const Text(
                    '吊销',
                    style: TextStyle(color: Color(0xffb3452f)),
                  ),
                ),
              ],
            ),
        ],
      ),
    );
  }
}

class _TaskTile extends StatelessWidget {
  const _TaskTile({
    required this.task,
    required this.deviceName,
    required this.timezone,
    required this.onTap,
    required this.onDelete,
    required this.busy,
  });
  final TaskRun task;
  final String deviceName;
  final String timezone;
  final VoidCallback onTap;
  final VoidCallback onDelete;
  final bool busy;
  @override
  Widget build(BuildContext context) => Surface(
    onTap: busy ? null : onTap,
    child: Row(
      children: [
        Container(
          width: 4,
          height: 38,
          decoration: BoxDecoration(
            color: taskStateColor(task.state),
            borderRadius: BorderRadius.circular(2),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                task.title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w600,
                ),
              ),
              if (task.result_summary.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6, bottom: 3),
                  child: Text(
                    reportPreview(task.result_summary),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 13,
                      color: muted,
                      height: 1.6,
                    ),
                  ),
                ),
              const SizedBox(height: 3),
              Text(
                '${task.agent} · $deviceName · ${originLabel(task.origin)}',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 12, color: muted),
              ),
            ],
          ),
        ),
        const SizedBox(width: 8),
        Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
              decoration: BoxDecoration(
                color: taskStateColor(task.state).withValues(alpha: .08),
                borderRadius: BorderRadius.circular(8),
              ),
              child: Text(
                taskStateLabel(task.state),
                style: TextStyle(
                  fontSize: 11,
                  color: taskStateColor(task.state),
                ),
              ),
            ),
            if (busy)
              const Padding(
                padding: EdgeInsets.all(12),
                child: SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
              )
            else if (!isActiveTask(task.state))
              PopupMenuButton<String>(
                tooltip: '任务操作',
                onSelected: (value) {
                  if (value == 'delete') onDelete();
                },
                itemBuilder: (_) => const [
                  PopupMenuItem(
                    value: 'delete',
                    child: Row(
                      children: [
                        Icon(Icons.delete_outline, size: 18),
                        SizedBox(width: 8),
                        Text('删除任务记录'),
                      ],
                    ),
                  ),
                ],
              )
            else
              const Padding(
                padding: EdgeInsets.all(12),
                child: Icon(Icons.chevron_right, size: 18, color: sage),
              ),
          ],
        ),
      ],
    ),
  );
}
