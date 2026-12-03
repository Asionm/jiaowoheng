import 'dart:async';
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/dates.dart';
import '../../shared/ui/components.dart';
import 'desktop_api.dart';
import 'desktop_labels.dart';
import 'task_actions.dart';
import 'prompt_dialog.dart';
import 'assign_form.dart';
import 'execution_report.dart';
import 'todo_picker.dart';

import 'package:flutter_markdown/flutter_markdown.dart';

Future<String?> openTaskDetail(
  BuildContext context,
  ApiClient api, {
  required String taskId,
  String title = '',
  String timezone = 'Asia/Shanghai',
}) => Navigator.of(context).push<String>(
  MaterialPageRoute(
    builder: (_) => TaskDetailPage(
      api: api,
      taskId: taskId,
      title: title,
      timezone: timezone,
    ),
  ),
);

class TaskDetailPage extends StatefulWidget {
  const TaskDetailPage({
    required this.api,
    required this.taskId,
    required this.title,
    required this.timezone,
    super.key,
  });
  final ApiClient api;
  final String taskId;
  final String title;
  final String timezone;
  @override
  State<TaskDetailPage> createState() => _TaskDetailPageState();
}

class _TaskDetailPageState extends State<TaskDetailPage> {
  late final _api = DesktopApi(widget.api);
  TaskRun? _task;
  final _events = <TaskEvent>[];
  final _artifacts = <TaskArtifact>[];
  List<BridgeLinkedTodo> _todos = [];
  int _tab = 0;
  final _eventIds = <int>{};
  final _artifactIds = <String>{};
  final _scroll = ScrollController();
  final _input = TextEditingController();
  int _cursor = 0;
  bool _loading = true, _busy = false, _showAllEvents = false;
  String? _error;
  StreamSubscription<AgentStreamEvent>? _sub;
  Timer? _retry;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  @override
  void dispose() {
    unawaited(_sub?.cancel());
    _retry?.cancel();
    _scroll.dispose();
    _input.dispose();
    super.dispose();
  }

  bool get _active => _task != null && isActiveTask(_task!.state);

  /// 分页读满：详情每页只带 200 条事件，产物与任务状态每页都会带回。
  Future<void> _refresh({bool silent = false}) async {
    if (!silent) setState(() => _loading = true);
    try {
      var cursor = 0;
      final events = <TaskEvent>[];
      final artifacts = <TaskArtifact>[];
      final eventIds = <int>{};
      final artifactIds = <String>{};
      TaskRun? task;
      List<BridgeLinkedTodo> todos = [];
      for (var page = 0; page < 32; page++) {
        final detail = await _api.detail(widget.taskId, cursor: cursor);
        task = detail.task;
        todos = detail.todos;
        for (final event in detail.events) {
          if (eventIds.add(event.id)) events.add(event);
        }
        for (final artifact in detail.artifacts) {
          if (artifactIds.add(artifact.id)) artifacts.add(artifact);
        }
        if (detail.events.isEmpty || detail.next_cursor <= cursor) break;
        cursor = detail.next_cursor;
      }
      if (!mounted) return;
      setState(() {
        _task = task;
        _todos = todos;
        _cursor = cursor;
        _events
          ..clear()
          ..addAll(events);
        _artifacts
          ..clear()
          ..addAll(artifacts);
        _eventIds
          ..clear()
          ..addAll(eventIds);
        _artifactIds
          ..clear()
          ..addAll(artifactIds);
        _error = null;
      });
      _followTail();
      if (_active) {
        _watch();
      } else {
        unawaited(_sub?.cancel());
        _sub = null;
      }
    } catch (e) {
      if (mounted && !silent) setState(() => _error = e.toString());
    } finally {
      if (mounted && !silent) setState(() => _loading = false);
    }
  }

  /// 订阅 NDJSON 进度流；断开、等待超时或传输层不支持时按游标续订，不丢不重。
  void _watch() {
    unawaited(_sub?.cancel());
    _sub = _api
        .progress(widget.taskId, _cursor)
        .listen(
          _onStreamEvent,
          onError: (_) => _scheduleResume(),
          onDone: () {
            if (_active) _scheduleResume();
          },
        );
  }

  void _scheduleResume() {
    _retry?.cancel();
    if (!_active || !mounted) return;
    _retry = Timer(const Duration(seconds: 2), () {
      if (mounted) unawaited(_refresh(silent: true));
    });
  }

  void _onStreamEvent(AgentStreamEvent ev) {
    switch (ev.event) {
      case 'meta':
      case 'done':
        final task = ev.data['task'];
        if (task is Map<String, dynamic> && mounted) {
          setState(() => _task = TaskRun.fromJson(task));
          if (ev.event == 'done') unawaited(_refresh(silent: true));
        }
      case 'delta':
        final data = ev.data['data'];
        if (data is Map<String, dynamic> && mounted) {
          final row = TaskEvent.fromJson(data);
          if (_eventIds.add(row.id)) {
            setState(() {
              _events.add(row);
              if (row.id > _cursor) _cursor = row.id;
            });
            _followTail();
          }
        }
      case 'waiting':
        final cursor = ev.data['cursor'];
        if (cursor is int && cursor > _cursor) setState(() => _cursor = cursor);
      default:
        final message = ev.data['message'];
        if (message is String && mounted) setState(() => _error = message);
    }
  }

  void _followTail() {
    if (_tab != 1 ||
        !_scroll.hasClients ||
        _scroll.position.extentAfter > 100) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _scroll.hasClients && _tab == 1) {
        _scroll.jumpTo(_scroll.position.maxScrollExtent);
      }
    });
  }

  Future<void> _run(Future<void> Function() action, String done) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
      if (mounted) notify(context, done);
      await _refresh(silent: true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _cancel() => _run(() async {
    await _api.cancel(widget.taskId);
  }, '已请求取消，桌面会终止进程');

  Future<void> _deleteTask() async {
    final task = _task;
    if (_busy || task == null || _active) return;
    if (!await confirmTaskDeletion(context, task.title) || !mounted) return;
    setState(() => _busy = true);
    try {
      await _api.deleteTask(task.id);
      if (mounted) {
        notify(context, '任务记录已删除，待办和电脑文件已保留');
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        notify(context, e.toString());
      }
    }
  }

  Future<void> _decide(bool approved) async {
    final reason = await _askReason(approved);
    if (reason == null || !mounted) return;
    await _run(() async {
      await _api.decide(widget.taskId, approved: approved, reason: reason);
    }, approved ? '批准已推给桌面' : '拒绝已推给桌面');
  }

  /// 审批可以只点一下；返回 null 表示用户放弃表态。
  Future<String?> _askReason(bool approved) => promptDialog(
    context,
    title: approved ? '批准这次执行？' : '拒绝这次执行？',
    message: approved
        ? 'Agent 动手前在等审批。批准后桌面才开始执行。'
        : '拒绝后桌面不会启动任何进程，任务以「桌面已拒绝」结束。',
    labelText: '理由（选填，桌面会看到）',
    maxLength: 200,
    confirmLabel: approved ? '批准' : '拒绝',
    cancelLabel: '先不',
  );

  Future<void> _sendInput() async {
    final text = _input.text.trim();
    if (text.isEmpty) return;
    await _run(() async {
      await _api.sendInput(widget.taskId, text);
    }, '补充已发送；是否被当前执行采纳以桌面回复为准');
    if (mounted && _error == null) _input.clear();
  }

  @override
  Widget build(BuildContext context) {
    final task = _task;
    final waiting = task?.state == 'awaiting_approval';
    return Scaffold(
      backgroundColor: canvas,
      appBar: AppBar(
        title: Text(
          task?.title ?? (widget.title.isEmpty ? '桌面任务' : widget.title),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        backgroundColor: canvas,
        scrolledUnderElevation: 0,
        actions: [
          if (task != null && !_active)
            IconButton(
              tooltip: '删除任务记录',
              onPressed: _busy || _loading ? null : _deleteTask,
              icon: const Icon(Icons.delete_outline),
            ),
          IconButton(
            tooltip: '刷新',
            onPressed: _loading ? null : _refresh,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => _refresh(),
        child: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 1100),
            child: ListView(
              controller: _scroll,
              padding: const EdgeInsets.fromLTRB(20, 12, 20, 110),
              children: [
                _TaskHeader(
                  task: task,
                  loading: _loading,
                  onCancel:
                      _busy ||
                          task == null ||
                          !isActiveTask(task.state) ||
                          task.cancel_requested_at != null
                      ? null
                      : _cancel,
                ),
                if (_error != null)
                  ErrorNotice(_error!, retry: () => _refresh()),
                if (waiting) _ApprovalNotice(onApprove: _decide, busy: _busy),
                const SizedBox(height: 16),
                PageTabs(
                  labels: const ['概览', '对话', '交付物', '执行记录'],
                  selected: _tab,
                  onSelected: (value) {
                    setState(() => _tab = value);
                    if (_scroll.hasClients) _scroll.jumpTo(0);
                  },
                ),
                const SizedBox(height: 16),
                if (_tab == 0 && task != null) _overview(task),
                if (_tab == 1) ...[
                  const Text(
                    '这次任务的对话',
                    style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  const Text(
                    '保留原始发言；工具和文件操作放在执行记录里。',
                    style: TextStyle(color: muted, fontSize: 12),
                  ),
                  const SizedBox(height: 16),
                  if (task != null) _dialogue('你 · 任务要求', task.prompt, true),
                  for (final event in _events.where(
                    (e) => const {
                      'message',
                      'question',
                      'answer',
                    }.contains(e.kind),
                  ))
                    _dialogue(
                      event.kind == 'answer' ? '你 · 补充要求' : '桌面 Agent',
                      eventText(event.payload),
                      event.kind == 'answer',
                    ),
                  if (!_events.any((e) => e.kind == 'message'))
                    const Text(
                      '还没有桌面 Agent 的对话回复。',
                      style: TextStyle(color: muted),
                    ),
                ],
                if (_tab == 2) ...[
                  if (_artifacts.isEmpty)
                    const EmptyState(
                      icon: Icons.folder_open_outlined,
                      title: '尚无交付物',
                      message: '桌面上报的报告、补丁和文件会出现在这里。',
                    ),
                  for (final artifact in _artifacts)
                    _ArtifactCard(
                      artifact: artifact,
                      loadImage: (item) =>
                          _api.artifactImage(widget.taskId, item.id),
                    ),
                ],
                if (_tab == 3) ...[
                  SectionHeading(
                    '执行记录',
                    action: _events.length > _tail
                        ? TextButton(
                            onPressed: () => setState(
                              () => _showAllEvents = !_showAllEvents,
                            ),
                            child: Text(_showAllEvents ? '只看最近' : '展开全部'),
                          )
                        : null,
                  ),
                  if (_events.isEmpty && !_loading)
                    const Text('桌面还没有上报过程事件。', style: TextStyle(color: muted)),
                  for (final event in _visibleEvents)
                    _EventRow(event: event, timezone: widget.timezone),
                ],
                if (task != null && task.error_code.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  Text(
                    '错误码：${task.error_code}'
                    '${task.exit_code == null ? '' : ' · 退出码 ${task.exit_code}'}',
                    style: const TextStyle(
                      fontSize: 12,
                      color: Color(0xffb3452f),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
      bottomNavigationBar: _active
          ? SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 6, 16, 6),
                child: Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _input,
                        enabled: !_busy,
                        maxLength: 4000,
                        decoration: const InputDecoration(
                          hintText: '补充任务要求（发送到桌面）',
                          counterText: '',
                          isDense: true,
                        ),
                        onSubmitted: (_) => _sendInput(),
                      ),
                    ),
                    const SizedBox(width: 8),
                    IconButton.filled(
                      onPressed: _busy ? null : _sendInput,
                      tooltip: '发送',
                      icon: const Icon(Icons.send_outlined, size: 18),
                    ),
                  ],
                ),
              ),
            )
          : null,
    );
  }

  Widget _overview(TaskRun task) => LayoutBuilder(
    builder: (context, constraints) {
      final report = ExecutionReport(
        task: task,
        events: _events,
        artifacts: _artifacts,
        onDiscuss: () =>
            Navigator.pop(context, executionDiscussion(task, _artifacts)),
        onContinue: _continueTask,
      );
      final details = Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SectionHeading('关联待办'),
          _linkedTodos(),
          const SizedBox(height: 12),
          Surface(
            child: ExpansionTile(
              tilePadding: EdgeInsets.zero,
              shape: const Border(),
              title: const Text(
                '原始任务要求',
                style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
              ),
              children: [
                SelectableText(
                  task.prompt,
                  style: const TextStyle(fontSize: 13, height: 1.7),
                ),
              ],
            ),
          ),
        ],
      );
      if (constraints.maxWidth >= 850) {
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(flex: 3, child: report),
            const SizedBox(width: 20),
            Expanded(flex: 2, child: details),
          ],
        );
      }
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [report, details],
      );
    },
  );

  Widget _dialogue(String author, String text, bool user) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: Surface(
      color: user ? mint : Colors.white,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(author, style: const TextStyle(color: muted, fontSize: 12)),
          const SizedBox(height: 8),
          MarkdownBody(
            data: text.isEmpty ? '（无正文）' : text,
            selectable: true,
            sizedImageBuilder: (_) => const Text('（图片请在交付物中查看）'),
          ),
        ],
      ),
    ),
  );

  Widget _linkedTodos() => Surface(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (_todos.isEmpty)
          const Text(
            '还没有关联待办。可以将本次执行归入已有待办。',
            style: TextStyle(color: muted, fontSize: 13),
          ),
        for (final todo in _todos) ...[
          Text(todo.title, style: const TextStyle(fontWeight: FontWeight.w600)),
          const SizedBox(height: 4),
          Text(
            todo.accepted
                ? '已验收本次执行${todo.status == 'completed' ? ' · 待办已完成' : ' · 待办后续已调整'}'
                : todo.status == 'completed'
                ? '待办已完成'
                : '等待你验收；执行状态与待办状态分别保留',
            style: const TextStyle(color: muted, fontSize: 12),
          ),
          if (_task?.state == 'succeeded' &&
              !todo.accepted &&
              todo.status != 'completed')
            Padding(
              padding: const EdgeInsets.only(top: 10, bottom: 10),
              child: FilledButton.tonalIcon(
                onPressed: _busy ? null : () => _accept(todo),
                icon: const Icon(Icons.check, size: 17),
                label: const Text('验收并完成待办'),
              ),
            ),
          const SizedBox(height: 8),
        ],
        TextButton.icon(
          onPressed: _busy ? null : _bindTodo,
          icon: const Icon(Icons.link, size: 17),
          label: const Text('关联待办'),
        ),
      ],
    ),
  );

  Future<void> _bindTodo() async {
    final todo = await pickDesktopTodo(context, widget.api);
    if (todo == null || !mounted) return;
    await _run(() => _api.bindTodo(widget.taskId, todo.id), '已关联待办');
  }

  Future<void> _accept(BridgeLinkedTodo todo) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('验收并完成待办？'),
        content: Text('确认这次交付满足「${todo.title}」的要求后，将完成待办并记录到「我的」时间线。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('再看看'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('确认验收'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    await _run(() => _api.acceptResult(widget.taskId, todo), '已验收，待办已完成');
  }

  Future<void> _continueTask() async {
    final task = _task;
    if (task == null) return;
    try {
      final devices = await _api.devices();
      if (!mounted) return;
      final next = await showDesktopAssignSheet(
        context,
        _api,
        devices: devices,
        initialTitle: task.title.length > 110
            ? task.title.substring(0, 110)
            : task.title,
        initialPrompt:
            '接着这次任务继续工作。先核对当前文件，不要假定上次已经完成。\n'
            '${executionDiscussion(task, _artifacts)}\n\n本次补充要求：',
        origin: _todos.isEmpty ? 'manual' : 'todo',
        originRef: _todos.firstOrNull?.id,
      );
      if (next == null || !mounted) return;
      final discussion = await openTaskDetail(
        context,
        widget.api,
        taskId: next.id,
        title: next.title,
        timezone: widget.timezone,
      );
      if (discussion != null && mounted) Navigator.pop(context, discussion);
    } catch (e) {
      if (mounted) notify(context, e.toString());
    }
  }

  static const _tail = 12;

  List<TaskEvent> get _visibleEvents =>
      _showAllEvents || _events.length <= _tail
      ? _events
      : _events.sublist(_events.length - _tail);
}

class _TaskHeader extends StatelessWidget {
  const _TaskHeader({required this.task, required this.loading, this.onCancel});
  final TaskRun? task;
  final bool loading;
  final VoidCallback? onCancel;
  @override
  Widget build(BuildContext context) {
    final value = task;
    if (value == null) {
      return Surface(
        child: Text(
          loading ? '载入中…' : '任务信息未取到',
          style: const TextStyle(fontSize: 13, color: muted),
        ),
      );
    }
    final lines = <String>[
      '${value.agent} · ${originLabel(value.origin)}',
      if (value.workdir.isNotEmpty) '目录 ${value.workdir}',
      if (value.permission_mode == 'ask') '执行前需审批',
      if (value.attempt > 1) '第 ${value.attempt} 次尝试',
    ];
    return Surface(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  value.title,
                  style: const TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                    height: 1.4,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Text(
                taskStateLabel(value.state),
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  color: taskStateColor(value.state),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          for (final line in lines)
            Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: Text(
                line,
                style: const TextStyle(fontSize: 12, color: muted),
              ),
            ),
          const SizedBox(height: 10),
          if (isActiveTask(value.state))
            OutlinedButton.icon(
              onPressed: onCancel,
              icon: const Icon(Icons.close, size: 16),
              label: Text(value.cancel_requested_at != null ? '正在取消…' : '取消'),
              style: OutlinedButton.styleFrom(foregroundColor: muted),
            ),
        ],
      ),
    );
  }
}

class _ApprovalNotice extends StatelessWidget {
  const _ApprovalNotice({required this.onApprove, required this.busy});
  final void Function(bool approved) onApprove;
  final bool busy;
  @override
  Widget build(BuildContext context) => Surface(
    color: mint,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          'Agent 在等你审批',
          style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 4),
        const Text(
          '确认任务要求与执行目录后批准，电脑就会开始执行。你也可以在电脑上处理这次审批。',
          style: TextStyle(fontSize: 12, height: 1.6, color: muted),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: FilledButton(
                onPressed: busy ? null : () => onApprove(true),
                child: const Text('批准'),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: OutlinedButton(
                onPressed: busy ? null : () => onApprove(false),
                style: OutlinedButton.styleFrom(
                  foregroundColor: const Color(0xffb3452f),
                ),
                child: const Text('拒绝'),
              ),
            ),
          ],
        ),
      ],
    ),
  );
}

class _EventRow extends StatelessWidget {
  const _EventRow({required this.event, required this.timezone});
  final TaskEvent event;
  final String timezone;
  @override
  Widget build(BuildContext context) {
    final payload = event.payload;
    final text = eventText(payload);
    final usage = event.kind == 'usage' ? eventUsageText(payload) : '';
    final name = payload['name'] ?? payload['path'];
    final detail = text.isEmpty && usage.isEmpty
        ? (name is String && name.isNotEmpty ? name : '')
        : '';
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 42,
            child: Text(
              clockLabel(event.created_at, timezone),
              style: const TextStyle(fontSize: 11, color: sage),
            ),
          ),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  eventKindLabel(event.kind),
                  style: const TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    color: forest,
                  ),
                ),
                if (text.isNotEmpty)
                  Text(
                    text,
                    style: TextStyle(
                      fontSize: 13,
                      height: 1.5,
                      fontFamily:
                          event.kind == 'tool_output' ||
                              event.kind == 'file_change'
                          ? 'monospace'
                          : null,
                    ),
                  ),
                if (usage.isNotEmpty)
                  Text(
                    usage,
                    style: const TextStyle(fontSize: 12, color: muted),
                  ),
                if (detail.isNotEmpty)
                  Text(
                    detail,
                    style: const TextStyle(
                      fontSize: 12,
                      color: muted,
                      fontFamily: 'monospace',
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _ArtifactCard extends StatelessWidget {
  const _ArtifactCard({required this.artifact, required this.loadImage});
  final TaskArtifact artifact;
  final Future<Uint8List?> Function(TaskArtifact) loadImage;
  @override
  Widget build(BuildContext context) {
    // 图片直接摊开给人看：截图是任务的结果本身，藏在要点开的折叠里等于没回显。
    if (artifact.kind == 'image' && artifact.asset_id != null) {
      return _ImageArtifactCard(
        artifact: artifact,
        loadImage: () => loadImage(artifact),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: ExpansionTile(
        tilePadding: EdgeInsets.zero,
        shape: const Border(),
        title: Text(
          artifact.name.isEmpty
              ? artifact.kind
              : '${artifact.name} · ${artifact.kind}',
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
        subtitle: Text(
          '${artifact.size} 字节${artifact.truncated ? ' · 已截断' : ''}',
          style: const TextStyle(fontSize: 11, color: muted),
        ),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (artifact.kind == 'report' && artifact.text.isNotEmpty)
            MarkdownBody(
              data: artifact.text,
              selectable: true,
              sizedImageBuilder: (_) => const Text('（图片请查看原文件）'),
            )
          else
            SelectableText(
              artifact.text.isEmpty ? '（无正文）' : artifact.text,
              style: const TextStyle(
                fontFamily: 'monospace',
                fontSize: 12,
                height: 1.5,
              ),
            ),
          const SizedBox(height: 8),
        ],
      ),
    );
  }
}

class _ImageArtifactCard extends StatefulWidget {
  const _ImageArtifactCard({required this.artifact, required this.loadImage});
  final TaskArtifact artifact;
  final Future<Uint8List?> Function() loadImage;
  @override
  State<_ImageArtifactCard> createState() => _ImageArtifactCardState();
}

class _ImageArtifactCardState extends State<_ImageArtifactCard> {
  Uint8List? _bytes;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _bytes = null;
    });
    final bytes = await widget.loadImage();
    if (!mounted) return;
    setState(() {
      _loading = false;
      _bytes = bytes;
    });
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          widget.artifact.name.isEmpty ? '桌面图片' : widget.artifact.name,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
        const SizedBox(height: 6),
        ClipRRect(
          borderRadius: BorderRadius.circular(12),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 620),
            child: _body(),
          ),
        ),
        const SizedBox(height: 4),
        Text(
          '${widget.artifact.size} 字节 · 由桌面生成',
          style: const TextStyle(fontSize: 11, color: muted),
        ),
      ],
    ),
  );

  Widget _body() {
    final bytes = _bytes;
    if (bytes != null) {
      return Image.memory(
        bytes,
        width: double.infinity,
        fit: BoxFit.contain,
      );
    }
    return SizedBox(
      width: double.infinity,
      height: 132,
      child: Center(
        child: _loading
            ? const CircularProgressIndicator(strokeWidth: 2)
            : Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const Icon(
                    Icons.image_not_supported_outlined,
                    color: muted,
                    size: 26,
                  ),
                  const SizedBox(height: 6),
                  TextButton(onPressed: _load, child: const Text('图片没取到，重试')),
                ],
              ),
      ),
    );
  }
}
