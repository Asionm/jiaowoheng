import 'dart:async';

import 'package:material_ui/material_ui.dart' hide Step;
import 'package:uuid/uuid.dart';

import '../../shared/api/client.dart';
import '../../shared/dates.dart';
import '../../shared/ui/components.dart';
import '../agent/public.dart';
import '../integrations/public.dart';
import '../life_capture/public.dart';
import '../planning/public.dart';

class WatchShell extends StatefulWidget {
  const WatchShell({
    required this.api,
    required this.user,
    required this.onUpdate,
    required this.onLogout,
    this.initialPage = 'home',
    super.key,
  });
  final ApiClient api;
  final Profile user;
  final ValueChanged<Profile> onUpdate;
  final Future<void> Function() onLogout;
  final String initialPage;
  @override
  State<WatchShell> createState() => _WatchShellState();
}

class _WatchShellState extends State<WatchShell> {
  String _page = 'home';
  late final RecordingTodoStore _recordings;
  void _recordingsChanged() {
    if (mounted) setState(() {});
  }

  List<Task> _tasks = [];
  PlanningSummary? _summary;
  String? _error;
  bool _loading = true, _saving = false, _more = false;
  double? _sleep;
  int? _energy;
  final _taskTitle = TextEditingController();
  late final _agent = AgentController(widget.api, userId: widget.user.id);

  @override
  void initState() {
    super.initState();
    _page = widget.initialPage;
    _agent.onClientAction = _onAction;
    _agent.load();
    _recordings = RecordingTodoStore(
      api: widget.api,
      userId: widget.user.id,
      onTasksChanged: () {
        if (mounted) _load();
      },
    )..addListener(_recordingsChanged);
    _recordings.start();
    _load();
    unawaited(_resumeFocus());
  }

  @override
  void dispose() {
    _recordings.dispose();
    _agent.dispose();
    _taskTitle.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(WatchShell oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.user != oldWidget.user) _load();
  }

  Future<void> _load({bool append = false}) async {
    if (mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final rows = (await widget.api.list(
        '/planning/tasks?status=pending&limit=50&offset=${append ? _tasks.length : 0}',
      )).map((v) => Task.fromJson(v as Map<String, dynamic>)).toList();
      PlanningSummary? summary;
      try {
        summary = PlanningSummary.fromJson(
          await widget.api.object('/planning/summary'),
        );
      } catch (_) {
        /* Older servers still expose the task list. */
      }
      if (mounted) {
        setState(() {
          _tasks = append ? [..._tasks, ...rows] : rows;
          _summary = summary;
          _more = rows.length == 50;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _refreshAll() async {
    if (mounted) setState(() => _loading = true);
    await _recordings.refresh(force: true);
    if (mounted) await _load();
  }

  Future<void> _write(Future<void> Function() action) async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await action();
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _focus({
    Map<String, dynamic>? resume,
    int minutes = 15,
    String? taskId,
    String taskLabel = '自由专注',
  }) async {
    await openFocusSession(
      context,
      widget.api,
      minutes: resume?['minutes'] as int? ?? minutes,
      taskId: resume?['taskId'] as String? ?? taskId,
      taskLabel: resume?['taskLabel'] as String? ?? taskLabel,
      resume: resume,
    );
    if (mounted) await _load();
  }

  Future<void> _resumeFocus() async {
    await WidgetsBinding.instance.endOfFrame;
    final run = await readFocusRun();
    if (!mounted || run == null) return;
    final deadline = run['deadlineMs'] as int?;
    if (deadline != null &&
        deadline < DateTime.now().millisecondsSinceEpoch - 600000) {
      await clearFocusRun();
      return;
    }
    await _focus(resume: run);
  }

  Future<void> _onAction(Map<String, dynamic> result) async {
    if (!mounted) return;
    if (result['client_action'] == 'start_focus') {
      await _focus(
        minutes: result['minutes'] as int,
        taskId: result['task_id'] as String?,
        taskLabel: result['task_label'] as String? ?? '自由专注',
      );
    } else if (result['client_action'] == 'open_page') {
      if (result['view'] == 'discover') {
        await _inspiration();
      } else {
        setState(
          () => _page = switch (result['page']) {
            'planning' => 'plan',
            'health' => 'health',
            'settings' || 'journal' => 'mine',
            _ => 'agent',
          },
        );
      }
    } else {
      await _load();
    }
  }

  Future<void> _inspiration() async {
    await Navigator.push<void>(
      context,
      MaterialPageRoute(builder: (_) => _WatchInspiration(api: widget.api)),
    );
    if (mounted) await _load();
  }

  Widget _entry(
    IconData icon,
    String title,
    VoidCallback action, {
    String? subtitle,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Surface(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      onTap: action,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 48),
        child: Row(
          children: [
            Icon(icon, size: 22, color: forest),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  if (subtitle != null)
                    Text(
                      subtitle,
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                ],
              ),
            ),
            const Icon(Icons.chevron_right, size: 18, color: muted),
          ],
        ),
      ),
    ),
  );

  List<Widget> _home() => [
    CaptureRecordingNotice(api: widget.api, userId: widget.user.id),
    Text(
      dayKey(userNow(widget.user.timezone)),
      style: const TextStyle(fontSize: 12, color: muted),
    ),
    if (widget.user.data_origin == 'simulated')
      const Text('随机演示数据', style: TextStyle(fontSize: 12, color: muted)),
    const SizedBox(height: 8),
    _entry(
      Icons.check_circle_outline,
      '计划',
      () => setState(() => _page = 'plan'),
      subtitle: _summary == null ? '查看待办与专注' : '今天 ${_summary!.open_today} 件待办',
    ),
    _entry(
      Icons.auto_awesome_outlined,
      'Agent',
      () => setState(() => _page = 'agent'),
      subtitle: '提问与确认操作',
    ),
    _entry(
      Icons.favorite_outline,
      '健康',
      () => setState(() => _page = 'health'),
      subtitle: '记录睡眠与精力',
    ),
    _entry(
      Icons.person_outline,
      '我的',
      () => setState(() => _page = 'mine'),
      subtitle: '账户与设置',
    ),
  ];

  List<Widget> _plan() => [
    if (_recordings.error != null)
      ErrorNotice(_recordings.error!, retry: _refreshAll),
    if (_tasks.isEmpty && !_loading) const Text('计划清空了，找点灵感吧'),
    OutlinedButton.icon(
      onPressed: _inspiration,
      icon: const Icon(Icons.auto_awesome_outlined, size: 18),
      label: const Text('去找灵感'),
    ),
    const SizedBox(height: 8),
    for (final task in _tasks)
      Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Surface(
          padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 4),
          child: Column(
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Checkbox(
                    value: false,
                    onChanged: _saving
                        ? null
                        : (_) => _write(() async {
                            await widget.api.object(
                              '/planning/tasks/${task.id}',
                              method: 'PATCH',
                              body: {
                                'version': task.version,
                                'status': 'completed',
                              },
                            );
                          }),
                  ),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.only(top: 11, right: 8),
                      child: Text(task.title),
                    ),
                  ),
                ],
              ),
              RecordingTodoAttachment(
                store: _recordings,
                taskId: task.id,
                timezone: widget.user.timezone,
                active: _page == 'plan',
              ),
            ],
          ),
        ),
      ),
    if (_more)
      TextButton(
        onPressed: _loading ? null : () => _load(append: true),
        child: const Text('更多待办'),
      ),
    TextField(
      controller: _taskTitle,
      maxLength: 200,
      decoration: const InputDecoration(labelText: '新待办', counterText: ''),
    ),
    const SizedBox(height: 8),
    FilledButton(
      onPressed: _saving
          ? null
          : () {
              final title = _taskTitle.text.trim();
              if (title.isEmpty) return;
              _write(() async {
                await widget.api.object(
                  '/planning/tasks',
                  method: 'POST',
                  body: {'title': title},
                );
                _taskTitle.clear();
              });
            },
      child: const Text('添加待办'),
    ),
    const SizedBox(height: 8),
    OutlinedButton.icon(
      onPressed: () => _focus(),
      icon: const Icon(Icons.timer_outlined, size: 18),
      label: const Text('专注 15 分钟'),
    ),
  ];

  List<Widget> _health() => !widget.user.preferences.health_visible
      ? [const Text('健康数据展示已关闭。可在手机设置中调整。')]
      : [
          const Text(
            '身心打卡',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
          ),
          const Text(
            '按自己的实际感受记录',
            style: TextStyle(fontSize: 12, color: muted),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<double>(
            initialValue: _sleep,
            isExpanded: true,
            decoration: const InputDecoration(labelText: '睡眠时长'),
            items: [
              for (var i = 0; i <= 48; i++)
                DropdownMenuItem(value: i / 2, child: Text('${i / 2} 小时')),
            ],
            onChanged: _saving
                ? null
                : (v) => setState(() => _sleep = v ?? _sleep),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<int>(
            initialValue: _energy,
            isExpanded: true,
            decoration: const InputDecoration(labelText: '当前精力'),
            items: [
              for (var i = 1; i <= 5; i++)
                DropdownMenuItem(value: i, child: Text('$i / 5')),
            ],
            onChanged: _saving
                ? null
                : (v) => setState(() => _energy = v ?? _energy),
          ),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _saving || (_sleep == null && _energy == null)
                ? null
                : () => _write(() async {
                    await widget.api.object(
                      '/health/checkins',
                      method: 'POST',
                      body: {
                        if (_sleep != null) 'sleep_hours': _sleep,
                        if (_energy != null) 'energy_rating': _energy,
                        'occurred_at': DateTime.now().toUtc().toIso8601String(),
                      },
                    );
                    if (mounted) notify(context, '身心记录已保存');
                  }),
            child: Text(_saving ? '保存中…' : '保存打卡'),
          ),
        ];

  List<Widget> _mine() => [
    Text(
      widget.user.display_name,
      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
    ),
    const SizedBox(height: 8),
    const Text('设置', style: TextStyle(color: muted)),
    const SizedBox(height: 8),
    _entry(Icons.mic_none, '录音设置', () async {
      await Navigator.push<void>(
        context,
        MaterialPageRoute(
          builder: (_) =>
              LifeCapturePage(api: widget.api, userId: widget.user.id),
        ),
      );
      if (mounted) await _load();
    }),
    _entry(Icons.watch_outlined, '数据连接', () async {
      await Navigator.push<void>(
        context,
        MaterialPageRoute(builder: (_) => ConnectionsPage(api: widget.api)),
      );
      if (mounted) await _load();
    }),
    OutlinedButton(
      onPressed: () async {
        final confirmed = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('退出登录？'),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('取消'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('退出'),
              ),
            ],
          ),
        );
        if (confirmed == true) {
          await _agent.clearDraft();
          await widget.onLogout();
        }
      },
      child: const Text('退出登录'),
    ),
  ];

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: _page == 'home',
    onPopInvokedWithResult: (didPop, _) {
      if (!didPop) setState(() => _page = 'home');
    },
    child: Scaffold(
      key: const ValueKey('watch-shell'),
      appBar: AppBar(
        toolbarHeight: 48,
        leading: _page == 'home'
            ? null
            : IconButton(
                tooltip: '回到首页',
                icon: const Icon(Icons.arrow_back),
                onPressed: () => setState(() => _page = 'home'),
              ),
        title: Text(switch (_page) {
          'plan' => '计划',
          'agent' => 'Agent',
          'health' => '健康',
          'mine' => '我的',
          _ => '交我衡',
        }, style: const TextStyle(fontSize: 18)),
        actions: [
          IconButton(
            tooltip: '刷新',
            icon: const Icon(Icons.refresh, size: 20),
            onPressed: _loading ? null : _refreshAll,
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: _page == 'agent'
            ? CompactAgentPage(controller: _agent, onDiscover: _inspiration)
            : RefreshIndicator(
                onRefresh: _load,
                child: ListView(
                  key: ValueKey('watch-$_page'),
                  padding: const EdgeInsets.fromLTRB(10, 4, 10, 20),
                  physics: const AlwaysScrollableScrollPhysics(),
                  children: [
                    if (_loading) const LinearProgressIndicator(minHeight: 2),
                    if (_error != null) ErrorNotice(_error!, retry: _load),
                    ...switch (_page) {
                      'plan' => _plan(),
                      'health' => _health(),
                      'mine' => _mine(),
                      _ => _home(),
                    },
                  ],
                ),
              ),
      ),
    ),
  );
}

class _WatchInspiration extends StatefulWidget {
  const _WatchInspiration({required this.api});
  final ApiClient api;
  @override
  State<_WatchInspiration> createState() => _WatchInspirationState();
}

class _WatchInspirationState extends State<_WatchInspiration> {
  List<Recommendation>? _items;
  String? _error;
  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final rows = (await widget.api.list('/agent/recommendations'))
          .map((v) => Recommendation.fromJson(v as Map<String, dynamic>))
          .toList();
      if (mounted) {
        setState(() {
          _items = rows;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('灵感')),
    body: SafeArea(
      top: false,
      child: ListView(
        padding: const EdgeInsets.all(10),
        children: [
          if (_error != null) ErrorNotice(_error!, retry: _load),
          if (_items == null && _error == null)
            const Center(child: CircularProgressIndicator()),
          if (_items?.isEmpty == true) const Text('暂时没有新的灵感，稍后再来看看。'),
          for (final item in _items ?? <Recommendation>[])
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: Surface(
                padding: const EdgeInsets.all(10),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      item.title,
                      style: const TextStyle(fontWeight: FontWeight.bold),
                    ),
                    Text(
                      item.reason,
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                    Text(
                      '${item.tasks.length} 项 · ${item.estimated_minutes} 分钟',
                      style: const TextStyle(fontSize: 12),
                    ),
                    if (item.data_origin == 'simulated')
                      const Text(
                        '演示数据',
                        style: TextStyle(fontSize: 12, color: muted),
                      ),
                    OutlinedButton(
                      onPressed: () async {
                        await Navigator.push<void>(
                          context,
                          MaterialPageRoute(
                            builder: (_) =>
                                _WatchTemplate(api: widget.api, item: item),
                          ),
                        );
                        if (mounted) await _load();
                      },
                      child: const Text('查看清单'),
                    ),
                  ],
                ),
              ),
            ),
        ],
      ),
    ),
  );
}

class _WatchTemplate extends StatefulWidget {
  const _WatchTemplate({required this.api, required this.item});
  final ApiClient api;
  final Recommendation item;
  @override
  State<_WatchTemplate> createState() => _WatchTemplateState();
}

class _WatchTemplateState extends State<_WatchTemplate> {
  late final _title = TextEditingController(text: widget.item.title);
  late final _selected = List<bool>.filled(widget.item.tasks.length, true);
  String _requestId = const Uuid().v4();
  bool _busy = false;
  String? _error;
  @override
  void dispose() {
    _title.dispose();
    super.dispose();
  }

  Future<void> _adopt() async {
    if (_busy || !_selected.any((v) => v) || _title.text.trim().isEmpty) return;
    setState(() => _busy = true);
    try {
      await widget.api.object(
        '/agent/recommendations/${widget.item.id}/adopt',
        method: 'POST',
        body: AdoptTemplate(
          request_id: _requestId,
          version: widget.item.version,
          title: _title.text.trim(),
          tasks: [
            for (var i = 0; i < widget.item.tasks.length; i++)
              if (_selected[i]) widget.item.tasks[i],
          ],
        ).toJson(),
      );
      if (mounted) {
        notify(context, '已加入我的列表');
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('清单详情')),
    body: SafeArea(
      top: false,
      child: ListView(
        padding: const EdgeInsets.all(10),
        children: [
          TextField(
            controller: _title,
            enabled: !_busy,
            maxLength: 200,
            onChanged: (_) => _requestId = const Uuid().v4(),
            decoration: const InputDecoration(
              labelText: '清单名称',
              counterText: '',
            ),
          ),
          for (var i = 0; i < widget.item.tasks.length; i++)
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: _selected[i],
              title: Text(
                widget.item.tasks[i].title,
                style: const TextStyle(fontSize: 14),
              ),
              subtitle: Text(
                widget.item.tasks[i].steps.join(' → '),
                style: const TextStyle(fontSize: 12),
              ),
              onChanged: _busy
                  ? null
                  : (v) => setState(() {
                      _selected[i] = v ?? false;
                      _requestId = const Uuid().v4();
                    }),
            ),
          if (_error != null) ErrorNotice(_error!),
          FilledButton(
            onPressed: _busy ? null : _adopt,
            child: Text(_busy ? '正在添加…' : '加入我的列表'),
          ),
        ],
      ),
    ),
  );
}
