import 'dart:async';

import 'package:material_ui/material_ui.dart' hide Step;
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import '../../shared/api/client.dart';
import '../desktop/public.dart';
import '../life_capture/public.dart';
import '../../shared/ui/components.dart';
import '../../shared/ui/sound.dart';
import '../../shared/ui/watch_layout.dart';
import '../recommendations/public.dart';
import 'focus_run_native.dart'
    if (dart.library.js_interop) 'focus_run_web.dart';
import 'task_create_sheet.dart';
import 'task_calendar.dart';
import 'task_recurrence_field.dart';

/// 计划页：V8 分区列表，先添加与完成，再按日期、重要和清单查看。
/// 到期时间按用户资料中的 IANA 时区换算；专注完成写入「我的」时间线。
class PlanningPage extends StatefulWidget {
  const PlanningPage({
    required this.api,
    required this.timezone,
    this.active = true,
    this.refreshToken = 0,
    this.onChanged,
    this.onOverdueChanged,
    this.onDesktopDiscussion,
    this.userId,
    this.preferAllTasks = false,
    super.key,
  });
  final ApiClient api;
  final String? userId;
  final bool preferAllTasks;
  final ValueChanged<String>? onDesktopDiscussion;
  final bool active;
  final String timezone;
  final int refreshToken;
  final VoidCallback? onChanged;
  final ValueChanged<int>? onOverdueChanged;
  @override
  State<PlanningPage> createState() => _PlanningPageState();
}

/// 逾期条数：只给底部导航「计划」的角标用，日历右上角不再标红催办。
/// 计划页还没被访问过时只能由 shell 自己取一次；拿不到就返回 null，
/// 不画角标，也不能因为计数失败拦住首页。
Future<int?> loadOverdueCount(ApiClient api) async {
  try {
    return PlanningSummary.fromJson(await api.object('/planning/summary'))
        .overdue;
  } catch (_) {
    return null;
  }
}

class _PlanningPageState extends State<PlanningPage> {
  static const _views = [
    ('all', '全部待办'),
    ('day', '当天'),
    ('important', '重要'),
    ('lists', '清单'),
    ('discover', '灵感'),
  ];
  static const _presets = [5, 15, 25, 45];

  List<Task> _tasks = []; // 未完成（status=pending）
  List<Task> _completed = []; // 最近完成的，可随时找回
  List<Task> _calendarTasks = [];
  bool _calendarLoading = false;
  String? _calendarError;
  int _calendarGeneration = 0;
  List<TaskList> _lists = [];
  List<TaskSuggestion> _suggestions = []; // 到期任务建议（同屏最多一条）
  PlanningSummary? _summary; // badge 计数：服务端全量统计，不靠本页列表数
  String _view = 'day'; // 默认给"当前这一天的安排"，其他分页由用户切走
  String _calendarMode = 'week'; // 默认展开周视图，周月共用日期网格。
  late DateTime _selectedDay;
  final _collapsed = <String>{}; // 收起的列表分组 / 未分组
  final _doneOpen = <String>{}; // 展开的"已完成"分组
  bool _creatingList = false;
  final _newListTitle = TextEditingController();
  bool _loading = true, _more = false;
  int _generation = 0;
  String? _error;

  // 番茄钟：客户端计时，全屏专注页计时，完成后把结果交给后端记录。
  int _preset = 25;
  String _focusTaskId = ''; // '' = 自由专注
  int _focusToday = 0;

  @override
  void initState() {
    super.initState();
    tzdata.initializeTimeZones();
    try {
      _location = tz.getLocation(widget.timezone);
    } catch (_) {
      _location = null; // 未知时区时回退设备本地时间
    }
    final now = _now;
    _selectedDay = DateTime(now.year, now.month, now.day);
    _view = widget.preferAllTasks ? 'all' : 'day';
    if (widget.userId != null) {
      _recordings = RecordingTodoStore(
        api: widget.api,
        userId: widget.userId!,
        onTasksRegistered: () {
          if (mounted) setState(() => _view = 'all');
        },
        onTasksChanged: () {
          if (mounted) {
            _load();
            widget.onChanged?.call();
          }
        },
      )..addListener(_recordingsChanged);
      _recordings!.active = widget.active;
      _recordings!.start();
    }
    _load();
  }

  @override
  void didUpdateWidget(PlanningPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.refreshToken != oldWidget.refreshToken) _load();
    if (oldWidget.timezone != widget.timezone) {
      try {
        _location = tz.getLocation(widget.timezone);
      } catch (_) {
        _location = null;
      }
    }
    if (!oldWidget.active && widget.active) {
      // 切回计划先看当前：上次停在清单或整月，回来还停在那儿就看不到今天要办的事。
      final now = _now;
      setState(() {
        _view = widget.preferAllTasks ? 'all' : 'day';
        _selectedDay = DateTime(now.year, now.month, now.day);
      });
    }
    if ((!oldWidget.active && widget.active) ||
        oldWidget.timezone != widget.timezone) {
      _load();
    }
    _recordings?.setActive(widget.active);
  }

  @override
  void dispose() {
    _recordings?.dispose();
    _newListTitle.dispose();
    super.dispose();
  }

  RecordingTodoStore? _recordings;
  void _recordingsChanged() {
    if (mounted) setState(() {});
  }

  tz.Location? _location;

  DateTime _localOf(String iso) {
    final due = DateTime.parse(iso);
    return _location == null
        ? due.toLocal()
        : tz.TZDateTime.from(due, _location!);
  }

  String _iso(DateTime local) =>
      (_location == null || local is tz.TZDateTime
              ? local
              : tz.TZDateTime(
                  _location!,
                  local.year,
                  local.month,
                  local.day,
                  local.hour,
                  local.minute,
                  local.second,
                  local.millisecond,
                  local.microsecond,
                ))
          .toUtc()
          .toIso8601String();

  DateTime get _now =>
      _location == null ? DateTime.now() : tz.TZDateTime.now(_location!);

  bool _isToday(DateTime d) {
    final now = _location == null
        ? DateTime.now()
        : tz.TZDateTime.now(_location!);
    return d.year == now.year && d.month == now.month && d.day == now.day;
  }

  DateTime? _localDue(Task t) => t.due_at == null ? null : _localOf(t.due_at!);

  Future<void> _refreshAll() async {
    await _recordings?.refresh(force: true);
    if (mounted) await _load();
  }

  Future<void> _load({bool append = false}) async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final values = (await widget.api.list(
        '/planning/tasks?status=pending&limit=50&offset=${append ? _tasks.length : 0}',
      )).map((v) => Task.fromJson(v as Map<String, dynamic>)).toList();
      final done = (await widget.api.list(
        '/planning/tasks?status=completed&limit=20',
      )).map((v) => Task.fromJson(v as Map<String, dynamic>)).toList();
      final focus = (await widget.api.list('/planning/focus?limit=20'))
          .map((v) => FocusRecord.fromJson(v as Map<String, dynamic>))
          .toList();
      final lists = (await widget.api.list('/planning/lists'))
          .map((v) => TaskList.fromJson(v as Map<String, dynamic>))
          .toList();
      List<TaskSuggestion> suggestions = [];
      try {
        suggestions = (await widget.api.list('/planning/suggestions'))
            .map((v) => TaskSuggestion.fromJson(v as Map<String, dynamic>))
            .toList();
      } catch (_) {
        // 建议获取失败不影响待办列表本身。
      }
      PlanningSummary? summary;
      try {
        summary = PlanningSummary.fromJson(
          await widget.api.object('/planning/summary'),
        );
      } catch (_) {
        // 计数拿不到就不显示徽标，下拉刷新会补上；不能拿本页前 50 条凑数。
      }
      int today = 0;
      for (final s in focus) {
        if (s.status == 'completed' && _isToday(_localOf(s.ended_at))) {
          today += s.minutes;
        }
      }
      if (mounted && generation == _generation) {
        setState(() {
          _tasks = append ? [..._tasks, ...values] : values;
          _more = values.length == 50;
          _completed = done;
          _focusToday = today;
          _lists = lists;
          _suggestions = suggestions;
          _summary = summary;
        });
        // 角标归 shell 持有：页面每次取到计数都推一次，完成逾期才不会留红点。
        if (summary != null) widget.onOverdueChanged?.call(summary.overdue);
        unawaited(_loadCalendar());
      }
    } catch (e) {
      if (mounted && generation == _generation) {
        setState(() => _error = e.toString());
      }
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
      }
    }
  }

  Future<void> _showDiscovery() async {
    await Navigator.push<void>(
      context,
      MaterialPageRoute(
        builder: (_) => DiscoveryPage(
          api: widget.api,
          onAdopted: () {
            _load();
            widget.onChanged?.call();
          },
        ),
      ),
    );
    if (mounted) _load();
  }

  Future<void> _patch(
    Task task,
    Map<String, dynamic> fields, {
    String? message,
  }) async {
    setState(() => _error = null);
    try {
      await widget.api.object(
        '/planning/tasks/${task.id}',
        method: 'PATCH',
        body: {...fields, 'version': task.version},
      );
      if (!mounted) return;
      if (message != null) notify(context, message);
      await _load();
    } catch (e) {
      if (!mounted) return;
      notify(context, '更新失败，已刷新为最新内容');
      await _load();
    }
  }

  Future<void> _toggleDone(Task task) => _patch(task, {
    'status': task.status == 'completed' ? 'pending' : 'completed',
  });

  Future<void> _edit(Task task) async {
    final title = TextEditingController(text: task.title);
    final minutes = TextEditingController(
      text: task.estimated_minutes?.toString() ?? '',
    );
    DateTime? due = task.due_at == null ? null : _localOf(task.due_at!);
    final route = DialogRoute<_TaskEdit>(
      context: context,
      builder: (context) => _EditDialog(
        task: task,
        title: title,
        minutes: minutes,
        due: due,
        lists: _lists,
        api: widget.api,
        onDesktopDiscussion: widget.onDesktopDiscussion,
        timezone: widget.timezone,
      ),
    );
    final result = await Navigator.of(context, rootNavigator: true).push(route);
    await route.completed;
    title.dispose();
    minutes.dispose();
    if (!mounted) return;
    if (result == null) {
      // 即使只改了步骤/星标没有保存字段，也同步列表里的进度计数。
      await _load();
      return;
    }
    if (result.focus) {
      setState(() => _focusTaskId = task.id);
      await _startFocus();
      return;
    }
    if (result.cancelled) {
      await _patch(task, {'status': 'cancelled'});
      return;
    }
    await _patch(task, {
      'title': result.title,
      if (result.minutes != null) 'estimated_minutes': result.minutes,
      'due_at': result.due == null ? null : _iso(result.due!),
      if (result.listId != null)
        'list_id': result.listId!.isEmpty ? null : result.listId,
      'recurrence': ?result.recurrence,
    });
  }

  // ---- 专注 ----

  Iterable<Task> get _availableTasks {
    final tasks = <String, Task>{};
    for (final task in [..._calendarTasks, ..._tasks, ..._completed]) {
      final current = tasks[task.id];
      if (current == null || task.version >= current.version) {
        tasks[task.id] = task;
      }
    }
    return tasks.values;
  }

  String _taskTitleOf(String id) {
    for (final t in _availableTasks) {
      if (t.id == id) return t.title;
    }
    return '自由专注';
  }

  Future<void> _startFocus() async {
    FocusScope.of(context).unfocus();
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        fullscreenDialog: true,
        builder: (_) => _FocusPage(
          api: widget.api,
          preset: _preset,
          taskId: _focusTaskId.isEmpty ? null : _focusTaskId,
          taskLabel: _focusTaskId.isEmpty ? '自由专注' : _taskTitleOf(_focusTaskId),
        ),
      ),
    );
    if (mounted) await _load();
  }

  // ---- 视图 ----

  bool _matchesView(Task task) {
    switch (_view) {
      case 'important':
        return task.important;
      case 'day':
        final due = _localDue(task);
        return due != null &&
            due.year == _selectedDay.year &&
            due.month == _selectedDay.month &&
            due.day == _selectedDay.day;
      case 'period':
        final due = _localDue(task);
        if (due == null) return false;
        if (_calendarMode == 'month') {
          return due.year == _selectedDay.year &&
              due.month == _selectedDay.month;
        }
        final days = calendarDays(_selectedDay, 'week');
        final day = DateTime(due.year, due.month, due.day);
        return !day.isBefore(days.first) && !day.isAfter(days.last);
      default:
        return true;
    }
  }

  bool get _isCalendarView => _view == 'day' || _view == 'period';

  List<Task> get _viewTasks =>
      (_isCalendarView
              ? _availableTasks.where((task) => task.status == 'pending')
              : _tasks)
          .where(_matchesView)
          .toList();
  List<Task> get _viewCompleted =>
      (_isCalendarView
              ? _availableTasks.where((task) => task.status == 'completed')
              : _completed)
          .where(_matchesView)
          .toList();

  @override
  Widget build(BuildContext context) => Scaffold(
    body: RefreshIndicator(
      onRefresh: _refreshAll,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.all(20),
        children: [
          const PageTitle('CALENDAR & DAILY PLAN', '你的安排，', '不止今天。'),
          _calendarCard(),
          if (_calendarLoading) const LinearProgressIndicator(minHeight: 2),
          if (_calendarError != null)
            ErrorNotice(_calendarError!, retry: _loadCalendar),
          const SizedBox(height: 16),
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            runSpacing: 8,
            children: [
              Text(
                _view == 'period'
                    ? (_calendarMode == 'week' ? '整周待办' : '整月待办')
                    : _view == 'day'
                    ? '${_selectedDay.month}月${_selectedDay.day}日 · ${_weekdayLabel(_selectedDay)}'
                    : '待办',
                style: const TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                ),
              ),
              Wrap(
                spacing: 4,
                runSpacing: 8,
                children: [
                  FilledButton.icon(
                    onPressed: _openAdd,
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('添加待办'),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 12),
          _viewSwitch(),
          const SizedBox(height: 12),
          if (_error != null) ErrorNotice(_error!, retry: _load),
          if (_recordings?.error != null)
            ErrorNotice(
              _recordings!.error!,
              retry: () => _recordings!.refresh(force: true),
            ),
          if (_loading)
            const Padding(
              padding: EdgeInsets.all(20),
              child: Center(child: CircularProgressIndicator()),
            ),
          if (_view == 'lists')
            Surface(
              padding: const EdgeInsets.fromLTRB(12, 6, 12, 12),
              child: _listsView(),
            )
          else
            _taskPanel(),
          if (_more)
            TextButton(
              onPressed: _loading ? null : () => _load(append: true),
              child: const Text('加载更多'),
            ),
          if (_suggestions.isNotEmpty) ...[
            const SizedBox(height: 12),
            _suggestionCard(_suggestions.first),
          ],
          const SectionHeading('留一段时间，专心做事'),
          _focusCard(),
          const SizedBox(height: 40),
        ],
      ),
    ),
  );

  Widget _viewSwitch() => PageTabs(
    labels: [for (final (_, label) in _views) label],
    selected: _views.indexWhere((view) => view.$1 == _view),
    onSelected: (index) {
      final view = _views[index].$1;
      if (view == 'discover') {
        _showDiscovery();
      } else {
        setState(() => _view = view);
      }
    },
  );

  /// 日历右上角只留「今天 N」这一个浅底徽标：不再用亮红色「逾期 N」催办，
  /// 逾期的事在待办行与建议卡里已经写清楚。
  /// 数字来自 /planning/summary 的全量统计——本页列表最多翻到前 50 条，
  /// 在这里自己数会把 60 说成 50，也就失去了「还剩多少没办」的意义。
  List<Widget> _summaryBadges() {
    final summary = _summary;
    if (summary == null) return const []; // 老服务器没有这个接口时不硬凑数字
    return [_badgeChip('今天 ${summary.open_today}')];
  }

  Widget _badgeChip(String label) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
    decoration: BoxDecoration(
      color: mint,
      borderRadius: BorderRadius.circular(999),
    ),
    child: Text(
      label,
      style: const TextStyle(
        fontSize: 11,
        fontWeight: FontWeight.w600,
        color: forest,
      ),
    ),
  );

  Widget _taskPanel() {
    final pending = _viewTasks;
    final completed = _viewCompleted;
    if (!_loading &&
        pending.isEmpty &&
        _error == null &&
        (!_isCalendarView || (!_calendarLoading && _calendarError == null))) {
      if (completed.isNotEmpty) {
        return Surface(
          child: _doneSection(key: 'view:$_view', done: completed),
        );
      }
      return _emptyTaskState();
    }
    return Surface(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(8, 8, 8, 10),
            child: Text(
              _view == 'day'
                  ? '所选日期 · ${pending.length} 项待办'
                  : '${pending.length} 项待办',
              style: const TextStyle(fontSize: 12, color: muted),
            ),
          ),
          for (var i = 0; i < pending.length; i++) ...[
            if (i > 0) const Divider(height: 1, color: line),
            _Entrance(
              key: ValueKey('entrance-$_view-${pending[i].id}'),
              index: i,
              child: _taskTile(pending[i]),
            ),
          ],
          if (completed.isNotEmpty) ...[
            const Divider(height: 16, color: line),
            _doneSection(key: 'view:$_view', done: completed),
          ],
        ],
      ),
    );
  }

  Widget _emptyTaskState() => EmptyState(
    icon: _view == 'important'
        ? Icons.star_outline_rounded
        : Icons.check_circle_outline,
    title: _tasks.isEmpty && _calendarTasks.isEmpty && _completed.isEmpty
        ? '计划清空了，找点灵感吧'
        : _view == 'important'
        ? '还没有标为重要的待办'
        : _view == 'day'
        ? '这一天没有到期的待办'
        : '从一件小事开始',
    message: _view == 'important'
        ? '点击待办右侧的星标，就能在这里找到。'
        : _view == 'day'
        ? '其他待办可在「全部待办」里查看。'
        : '点右上方「添加待办」，填个名称就能保存。',
    action: FilledButton.icon(
      onPressed: _showDiscovery,
      icon: const Icon(Icons.auto_awesome_outlined),
      label: const Text('去找灵感'),
    ),
  );

  Widget _focusCard() {
    return Surface(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  '专注一下',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                ),
              ),
              Text(
                '今日专注 $_focusToday 分钟',
                style: const TextStyle(fontSize: 12, color: sage),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final p in _presets)
                ChoiceChip(
                  label: Text('$p 分钟'),
                  selected: _preset == p,
                  onSelected: (_) => setState(() => _preset = p),
                ),
            ],
          ),
          const SizedBox(height: 10),
          DropdownMenu<String>(
            expandedInsets: EdgeInsets.zero,
            width: double.infinity,
            initialSelection: _focusTaskId,
            dropdownMenuEntries: [
              const DropdownMenuEntry(value: '', label: '自由专注'),
              for (final t in _tasks.take(20))
                DropdownMenuEntry(value: t.id, label: t.title),
            ],
            onSelected: (v) => setState(() => _focusTaskId = v ?? ''),
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: _startFocus,
              icon: const Icon(Icons.timer_outlined),
              label: const Text('开始专注'),
            ),
          ),
        ],
      ),
    );
  }

  // ---- 日历：默认周视图，周月使用同一选择与添加链路 ----

  Widget _calendarCard() {
    final counts = <DateTime, int>{};
    for (final task in _availableTasks) {
      final due = _localDue(task);
      if (due == null) continue;
      final day = DateTime(due.year, due.month, due.day);
      counts.update(day, (value) => value + 1, ifAbsent: () => 1);
    }
    return TaskCalendar(
      selectedDay: _selectedDay,
      today: _now,
      mode: _calendarMode,
      countByDay: counts,
      badges: _summaryBadges(),
      onSelectDay: _selectDay,
      onModeChanged: (value) {
        setState(() => _calendarMode = value);
        unawaited(_loadCalendar());
      },
      onNavigate: _navigateCalendar,
      onToday: () => _selectDay(DateTime(_now.year, _now.month, _now.day)),
      onShowPeriod: () => setState(() => _view = 'period'),
    );
  }

  void _selectDay(DateTime day) {
    setState(() {
      _selectedDay = day;
      _view = 'day';
    });
    unawaited(_loadCalendar());
  }

  Future<void> _loadCalendar() async {
    final generation = ++_calendarGeneration;
    final days = calendarDays(_selectedDay, _calendarMode);
    final end = days.last;
    final values = <Task>[];
    setState(() {
      _calendarLoading = true;
      _calendarError = null;
    });
    try {
      var offset = 0;
      while (true) {
        final query = Uri(
          queryParameters: {
            'due_from': _iso(days.first),
            'due_to': _iso(DateTime(end.year, end.month, end.day + 1)),
            'limit': '100',
            'offset': '$offset',
          },
        ).query;
        final page = await widget.api.list('/planning/tasks?$query');
        if (!mounted || generation != _calendarGeneration) return;
        values.addAll(
          page
              .map((value) => Task.fromJson(value as Map<String, dynamic>))
              .where((task) => task.status != 'cancelled'),
        );
        if (page.length < 100) break;
        offset += page.length;
      }
      setState(() => _calendarTasks = values);
    } catch (error) {
      if (mounted && generation == _calendarGeneration) {
        setState(() => _calendarError = '日期待办暂时未能加载：$error');
      }
    } finally {
      if (mounted && generation == _calendarGeneration) {
        setState(() => _calendarLoading = false);
      }
    }
  }

  void _navigateCalendar(int direction) {
    final selected = _selectedDay;
    if (_calendarMode == 'week') {
      _selectDay(
        DateTime(selected.year, selected.month, selected.day + direction * 7),
      );
      return;
    }
    final target = DateTime(selected.year, selected.month + direction);
    final last = DateTime(target.year, target.month + 1, 0).day;
    _selectDay(
      DateTime(
        target.year,
        target.month,
        selected.day > last ? last : selected.day,
      ),
    );
  }

  // ---- 列表归集 ----

  Future<void> _submitNewList() async {
    final title = _newListTitle.text.trim();
    if (title.isEmpty) return;
    try {
      await widget.api.object(
        '/planning/lists',
        method: 'POST',
        body: {'title': title},
      );
      if (!mounted) return;
      unawaited(SoundFx.play(SoundEffect.success));
      setState(() {
        _newListTitle.clear();
        _creatingList = false;
      });
      await _load();
    } catch (e) {
      if (mounted) notify(context, '创建失败：${e.toString()}');
    }
  }

  void _cancelNewList() => setState(() {
    _newListTitle.clear();
    _creatingList = false;
  });

  Future<void> _listMenu(TaskList list) async {
    final action = await showAppBottomSheet<String>(
      context: context,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.edit_outlined),
              title: const Text('重命名'),
              onTap: () => Navigator.of(context).pop('rename'),
            ),
            ListTile(
              leading: const Icon(
                Icons.delete_outline,
                color: Colors.redAccent,
              ),
              title: const Text(
                '删除清单',
                style: TextStyle(color: Colors.redAccent),
              ),
              onTap: () => Navigator.of(context).pop('delete'),
            ),
          ],
        ),
      ),
    );
    if (!mounted || action == null) return;
    if (action == 'rename') {
      await _renameList(list);
    } else if (action == 'delete') {
      await _deleteList(list);
    }
  }

  Future<void> _renameList(TaskList list) async {
    final controller = TextEditingController(text: list.title);
    final route = DialogRoute<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('重命名清单'),
        content: TextField(
          controller: controller,
          maxLength: 200,
          autofocus: true,
          decoration: const InputDecoration(labelText: '清单名称'),
          onSubmitted: (v) => Navigator.of(context).pop(v.trim()),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(controller.text.trim()),
            child: const Text('保存'),
          ),
        ],
      ),
    );
    final title = await Navigator.of(context, rootNavigator: true).push(route);
    await route.completed;
    controller.dispose();
    if (title == null || title.isEmpty || title == list.title || !mounted) {
      return;
    }
    try {
      await widget.api.object(
        '/planning/lists/${list.id}',
        method: 'PATCH',
        body: {'title': title},
      );
      await _load();
    } catch (e) {
      if (mounted) notify(context, '重命名失败：${e.toString()}');
    }
  }

  Future<void> _deleteList(TaskList list) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('删除清单'),
        content: Text('删除「${list.title}」后，里面的待办仍会保留。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('删除'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await widget.api.object('/planning/lists/${list.id}', method: 'DELETE');
      if (!mounted) return;
      notify(context, '清单已删除，待办仍保留');
      await _load();
    } catch (e) {
      if (mounted) notify(context, '删除失败：${e.toString()}');
    }
  }

  /// 可收起的分组头。
  Widget _groupHeader({
    required String key,
    required String title,
    required int count,
    required int doneCount,
    IconData icon = Icons.folder,
    bool menu = false,
    VoidCallback? onAdd,
  }) {
    final open = !_collapsed.contains(key);
    return Row(
      children: [
        Expanded(
          child: InkWell(
            onTap: () => setState(
              () => open ? _collapsed.add(key) : _collapsed.remove(key),
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    open
                        ? Icons.keyboard_arrow_down
                        : Icons.keyboard_arrow_right,
                    size: 22,
                    color: sage,
                  ),
                  const SizedBox(width: 2),
                  Icon(icon, size: 16, color: forest),
                  const SizedBox(width: 6),
                  Flexible(
                    child: Text(
                      title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontWeight: FontWeight.bold,
                        color: forest,
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Text(
                    doneCount > 0 ? '$count · ✓$doneCount' : '$count',
                    style: const TextStyle(fontSize: 12, color: sage),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (onAdd != null)
          IconButton(
            tooltip: '添加到$title',
            iconSize: 20,
            onPressed: onAdd,
            icon: const Icon(Icons.add, color: forest),
          ),
        if (menu)
          IconButton(
            tooltip: '清单操作',
            iconSize: 20,
            onPressed: () => _listMenu(_lists.firstWhere((l) => l.id == key)),
            icon: const Icon(Icons.more_vert, color: sage),
          ),
      ],
    );
  }

  /// "已完成 n" 折叠区，默认收起，点开后可取消勾选找回。
  Widget _doneSection({required String key, required List<Task> done}) {
    final open = _doneOpen.contains(key);
    void toggle() =>
        setState(() => open ? _doneOpen.remove(key) : _doneOpen.add(key));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          container: true,
          button: true,
          label: '已完成 ${done.length}',
          value: open ? '已展开' : '已收起',
          onTap: toggle,
          excludeSemantics: true,
          child: InkWell(
            onTap: toggle,
            child: Padding(
              padding: const EdgeInsets.only(top: 4, bottom: 2),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    open
                        ? Icons.keyboard_arrow_down
                        : Icons.keyboard_arrow_right,
                    size: 18,
                    color: sage,
                  ),
                  const SizedBox(width: 4),
                  Text(
                    '已完成 ${done.length}',
                    style: const TextStyle(
                      fontSize: 13,
                      color: sage,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (open) ...done.map(_taskTile),
      ],
    );
  }

  Widget _newListTile() {
    if (_creatingList) {
      return Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Row(
          children: [
            Expanded(
              child: TextField(
                controller: _newListTitle,
                autofocus: true,
                enabled: !_loading,
                decoration: const InputDecoration(
                  labelText: '清单名称',

                  isDense: true,
                ),
                onSubmitted: (_) => _submitNewList(),
              ),
            ),
            IconButton(
              tooltip: '创建',
              onPressed: _submitNewList,
              icon: const Icon(Icons.check, color: forest),
            ),
            IconButton(
              tooltip: '取消',
              onPressed: _cancelNewList,
              icon: const Icon(Icons.close, color: sage),
            ),
          ],
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: TextButton.icon(
        onPressed: () => setState(() => _creatingList = true),
        icon: const Icon(Icons.add, size: 18),
        label: const Text('新建清单'),
      ),
    );
  }

  Widget _listsView() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final list in _lists) _listGroup(list),
        _ungroupedGroup(),
        _newListTile(),
      ],
    );
  }

  Widget _listGroup(TaskList list) {
    final inList = _tasks.where((t) => t.list_id == list.id).toList();
    final doneIn = _completed.where((t) => t.list_id == list.id).toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _groupHeader(
          key: list.id,
          title: list.title,
          count: inList.length,
          doneCount: doneIn.length,
          menu: true,
          onAdd: () => _openAdd(initialListId: list.id),
        ),
        if (!_collapsed.contains(list.id)) ...[
          ...inList.map(_taskTile),
          if (inList.isEmpty && doneIn.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 6),
              child: Text(
                '还没有待办。',
                style: TextStyle(fontSize: 12, color: sage),
              ),
            ),
          if (doneIn.isNotEmpty)
            _doneSection(key: '${list.id}:done', done: doneIn),
        ],
      ],
    );
  }

  Widget _ungroupedGroup() {
    final ungrouped = _tasks.where((t) => t.list_id == null).toList();
    final doneUngrouped = _completed.where((t) => t.list_id == null).toList();
    if (ungrouped.isEmpty && doneUngrouped.isEmpty) {
      return const SizedBox.shrink();
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 10),
          child: _groupHeader(
            key: 'ungrouped',
            title: '未分组',
            count: ungrouped.length,
            doneCount: doneUngrouped.length,
            icon: Icons.folder_off_outlined,
          ),
        ),
        if (!_collapsed.contains('ungrouped')) ...[
          ...ungrouped.map(_taskTile),
          if (doneUngrouped.isNotEmpty)
            _doneSection(key: 'ungrouped:done', done: doneUngrouped),
        ],
      ],
    );
  }

  // ---- 待办主动建议（第一期：到期任务准备）----

  String _weekdayLabel(DateTime d) =>
      const ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][d.weekday - 1];

  String _dueLabel(DateTime d) => '${d.month}月${d.day}日 ${_weekdayLabel(d)}';

  /// 建议卡：文案 + 真实到期时间作依据 + 改期/稍后/先不用。
  Widget _suggestionCard(TaskSuggestion s) {
    final due = _localDue(s.task);
    final headline = s.kind == 'overdue'
        ? '「${s.task.title}」已逾期${s.days_over > 0 ? ' ${s.days_over} 天' : ''}，还保留这件事吗？'
        : '「${s.task.title}」今天到期。需要改个时间吗？';
    return Surface(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  s.kind == 'overdue'
                      ? Icons.schedule_outlined
                      : Icons.event_available_outlined,
                  size: 18,
                  color: sage,
                ),
                const SizedBox(width: 8),
                const Text(
                  '小提醒',
                  style: TextStyle(
                    fontSize: 12,
                    color: muted,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(headline, style: const TextStyle(color: ink, height: 1.5)),
            if (due != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  '依据：到期时间 ${_dueLabel(due)}${due.hour != 0 || due.minute != 0 ? ' ${due.hour.toString().padLeft(2, '0')}:${due.minute.toString().padLeft(2, '0')}' : ''}',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              ),
            const SizedBox(height: 10),
            Row(
              children: [
                FilledButton.tonal(
                  style: FilledButton.styleFrom(
                    backgroundColor: forest,
                    foregroundColor: Colors.white,
                    visualDensity: VisualDensity.compact,
                  ),
                  onPressed: () => _rescheduleFromSuggestion(s),
                  child: const Text('改个时间'),
                ),
                const SizedBox(width: 8),
                TextButton(
                  onPressed: () => _handleSuggestion(s, '/postpone', '已放到明天再看'),
                  child: const Text('稍后'),
                ),
                TextButton(
                  onPressed: () => _handleSuggestion(s, '/dismiss', '不会再提醒这件事'),
                  child: const Text('先不用'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _handleSuggestion(
    TaskSuggestion s,
    String action,
    String message,
  ) async {
    setState(() => _error = null);
    try {
      await widget.api.object(
        '/planning/suggestions/${s.id}$action',
        method: 'POST',
      );
      if (!mounted) return;
      notify(context, message);
      setState(() => _suggestions.removeWhere((v) => v.id == s.id));
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  /// 确认行动：选新日期（时刻沿用原到期时间），服务端重验乐观锁后改期。
  Future<void> _rescheduleFromSuggestion(TaskSuggestion s) async {
    final due = _localDue(s.task);
    final picked = await showDatePicker(
      context: context,
      initialDate: due?.add(const Duration(days: 1)) ?? DateTime.now(),
      firstDate: DateTime.now().subtract(const Duration(days: 1)),
      lastDate: DateTime.now().add(const Duration(days: 365)),
    );
    if (picked == null || !mounted) return;
    final base = due ?? DateTime.now();
    final newDue = DateTime(
      picked.year,
      picked.month,
      picked.day,
      base.hour,
      base.minute,
    );
    setState(() => _error = null);
    try {
      final updated = await widget.api.object(
        '/planning/suggestions/${s.id}/reschedule',
        method: 'POST',
        body: {'new_due_at': _iso(newDue), 'version': s.task.version},
      );
      if (!mounted) return;
      notify(context, '已改到 ${_dueLabel(_localOf(updated['due_at']))}');
      setState(() {
        _suggestions.removeWhere((v) => v.id == s.id);
        final index = _tasks.indexWhere((t) => t.id == s.task.id);
        if (index != -1) {
          _tasks[index] = Task.fromJson(updated);
        }
      });
      unawaited(_loadCalendar());
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Widget _taskTile(Task task) {
    final done = task.status == 'completed';
    final cancelled = task.status == 'cancelled';
    final due = _localDue(task);
    final overdue = !done && !cancelled && due != null && due.isBefore(_now);
    String? listTitle;
    for (final list in _lists) {
      if (list.id == task.list_id) listTitle = list.title;
    }
    final details = <String>[
      if (due != null) '${overdue ? '已逾期 · ' : ''}${_taskDueLabel(due)}',
      if (task.estimated_minutes != null) '${task.estimated_minutes} 分钟',
      if (task.total_steps > 0) '子待办 ${task.done_steps}/${task.total_steps}',
      if (_view != 'lists' && listTitle != null) listTitle,
      if (task.recurrence != null) '重复',
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          container: true,
          explicitChildNodes: true,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 5),
            child: Row(
              children: [
                Tooltip(
                  message: '${done ? '恢复待办' : '完成待办'}：${task.title}',
                  excludeFromSemantics: true,
                  child: Semantics(
                    container: true,
                    label: '${done ? '恢复待办' : '完成待办'}：${task.title}',
                    checked: done,
                    enabled: !cancelled,
                    onTap: cancelled ? null : () => _toggleDone(task),
                    excludeSemantics: true,
                    child: _DoneCheckbox(
                      done: done,
                      onTap: cancelled ? null : () => _toggleDone(task),
                    ),
                  ),
                ),
                const SizedBox(width: 4),
                Expanded(
                  child: Semantics(
                    container: true,
                    button: true,
                    label: '查看待办：${task.title}',
                    value: details.join(' · '),
                    enabled: !cancelled,
                    onTap: cancelled ? null : () => _edit(task),
                    excludeSemantics: true,
                    child: InkWell(
                      borderRadius: BorderRadius.circular(8),
                      onTap: cancelled ? null : () => _edit(task),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(vertical: 10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              task.title,
                              style: TextStyle(
                                fontSize: 15,
                                height: 1.45,
                                decoration: done || cancelled
                                    ? TextDecoration.lineThrough
                                    : null,
                                color: done || cancelled ? muted : ink,
                                fontWeight: task.important && !done
                                    ? FontWeight.w600
                                    : FontWeight.w500,
                              ),
                            ),
                            if (details.isNotEmpty) ...[
                              const SizedBox(height: 4),
                              Text(
                                details.join(' · '),
                                style: TextStyle(
                                  fontSize: 12,
                                  height: 1.5,
                                  color: overdue ? Colors.redAccent : muted,
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                if (!cancelled)
                  _StarToggle(
                    important: task.important,
                    onPressed: () =>
                        _patch(task, {'important': !task.important}),
                  ),
              ],
            ),
          ),
        ),
        if (_recordings != null)
          RecordingTodoAttachment(
            store: _recordings!,
            taskId: task.id,
            timezone: widget.timezone,
            active: widget.active,
          ),
      ],
    );
  }

  String _taskDueLabel(DateTime due) {
    final today = DateTime(_now.year, _now.month, _now.day);
    final day = DateTime(due.year, due.month, due.day);
    final date = day == today
        ? '今天'
        : day == today.add(const Duration(days: 1))
        ? '明天'
        : due.year == today.year
        ? '${due.month}/${due.day}'
        : '${due.year}/${due.month}/${due.day}';
    return '$date ${due.hour.toString().padLeft(2, '0')}:${due.minute.toString().padLeft(2, '0')}';
  }

  Future<void> _openAdd({DateTime? initialDue, String? initialListId}) async {
    final created = await showAppBottomSheet<Task>(
      context: context,
      isScrollControlled: true,
      builder: (context) => TaskCreateSheet(
        api: widget.api,
        lists: _lists,
        iso: _iso,
        initialDue:
            initialDue ??
            (_view == 'day'
                ? DateTime(
                    _selectedDay.year,
                    _selectedDay.month,
                    _selectedDay.day,
                    23,
                    59,
                  )
                : null),
        initialListId: initialListId,
        now: _now,
      ),
    );
    if (created != null && mounted) {
      unawaited(SoundFx.play(SoundEffect.success));
      notify(context, '待办已保存');
      if (!_matchesView(created)) setState(() => _view = 'all');
      await _load();
    }
  }
}

// ---- 动效小组件：勾选弹性、星标弹跳、条目入场 ----

/// 完成勾选：填充与勾形过渡，刚完成时整体弹性缩放一下并播放音效。
class _DoneCheckbox extends StatefulWidget {
  const _DoneCheckbox({required this.done, required this.onTap});
  final bool done;
  final VoidCallback? onTap;
  @override
  State<_DoneCheckbox> createState() => _DoneCheckboxState();
}

class _DoneCheckboxState extends State<_DoneCheckbox>
    with SingleTickerProviderStateMixin {
  // elasticOut 在 t=0 时为 0，静止值必须是 1，否则圆圈被缩成不可见。
  late final _bounce = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 420),
    value: 1,
  );

  @override
  void didUpdateWidget(_DoneCheckbox oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.done && !oldWidget.done) {
      unawaited(SoundFx.play(SoundEffect.todoDone));
      _bounce.forward(from: 0);
    }
  }

  @override
  void dispose() {
    _bounce.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final done = widget.done;
    return IconButton(
      onPressed: widget.onTap,
      icon: ScaleTransition(
        scale: CurvedAnimation(parent: _bounce, curve: Curves.elasticOut),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOutCubic,
          width: 22,
          height: 22,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: done ? forest : Colors.transparent,
            border: Border.all(color: done ? forest : sage, width: 1.8),
          ),
          child: AnimatedScale(
            duration: const Duration(milliseconds: 180),
            scale: done ? 1 : 0,
            child: const Icon(Icons.check, size: 14, color: Colors.white),
          ),
        ),
      ),
    );
  }
}

/// 星标：点亮时向右弹一下，并伴随轻点击音。
class _StarToggle extends StatefulWidget {
  const _StarToggle({required this.important, required this.onPressed});
  final bool important;
  final VoidCallback onPressed;
  @override
  State<_StarToggle> createState() => _StarToggleState();
}

class _StarToggleState extends State<_StarToggle>
    with SingleTickerProviderStateMixin {
  late final _pop = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 320),
    value: 1,
  );

  @override
  void didUpdateWidget(_StarToggle oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.important && !oldWidget.important) {
      unawaited(SoundFx.play(SoundEffect.tap));
      _pop.forward(from: 0);
    }
  }

  @override
  void dispose() {
    _pop.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => IconButton(
    tooltip: widget.important ? '取消星标' : '标为重要',
    onPressed: widget.onPressed,
    icon: ScaleTransition(
      scale: CurvedAnimation(parent: _pop, curve: Curves.elasticOut),
      child: Icon(
        widget.important ? Icons.star_rounded : Icons.star_outline_rounded,
        size: 22,
        color: widget.important ? const Color(0xffe0a45c) : sage,
      ),
    ),
  );
}

/// 列表条目入场：淡入 + 上滑，index 决定轻微的先后错落。
class _Entrance extends StatelessWidget {
  const _Entrance({required this.index, required this.child, super.key});
  final int index;
  final Widget child;
  @override
  Widget build(BuildContext context) => TweenAnimationBuilder<double>(
    tween: Tween(begin: 0, end: 1),
    duration: Duration(milliseconds: 240 + (index.clamp(0, 6) * 35)),
    curve: Curves.easeOutCubic,
    builder: (context, value, child) => Opacity(
      opacity: value,
      child: Transform.translate(
        offset: Offset(0, (1 - value) * 14),
        child: child,
      ),
    ),
    child: child,
  );
}

// ---- 全屏专注模式：只剩时间 ----

Future<void> openFocusSession(
  BuildContext context,
  ApiClient api, {
  int minutes = 25,
  String? taskId,
  String taskLabel = '自由专注',
  Map<String, dynamic>? resume,
}) => Navigator.of(context).push<void>(
  MaterialPageRoute(
    fullscreenDialog: true,
    builder: (_) => _FocusPage(
      api: api,
      preset: minutes,
      taskId: taskId,
      taskLabel: taskLabel,
      resume: resume,
    ),
  ),
);

class _FocusPage extends StatefulWidget {
  const _FocusPage({
    required this.api,
    required this.preset,
    required this.taskId,
    required this.taskLabel,
    this.resume,
  });
  final ApiClient api;
  final int preset;
  final String? taskId;
  final String taskLabel;

  /// 页面刷新前那次专注的记录；null 表示新开一轮。
  final Map<String, dynamic>? resume;
  @override
  State<_FocusPage> createState() => _FocusPageState();
}

class _FocusPageState extends State<_FocusPage> with WidgetsBindingObserver {
  late int _remain = widget.preset * 60;
  bool _paused = false, _recording = false;
  Timer? _ticker;
  // 背景环境音：沿用上次的选择与音量。
  AmbientSound? _ambience = SoundFx.lastAmbience;
  double _ambVolume = SoundFx.lastAmbienceVolume;
  bool _backgrounded = false, _exitOpen = false;
  bool _ambienceFailed = false;
  int _audioRequest = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _syncAmbience();
    final resume = widget.resume;
    if (resume == null) {
      _persist();
    } else {
      _remain = _resumedSeconds(resume);
      _paused = resume['deadlineMs'] == null;
      if (_remain <= 0) {
        // 页面关着的时候时间照走：一进来就按完成记下这一段，而不是当作没发生。
        _remain = 0;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _finish('completed');
        });
        return;
      }
    }
    if (!_paused) _run();
  }

  /// 记录只存墙上时钟：跑动中存截止时间，暂停存剩下的秒数，恢复时反算还剩多久。
  static int _resumedSeconds(Map<String, dynamic> run) {
    if (run['deadlineMs'] case final int deadline) {
      return ((deadline - DateTime.now().millisecondsSinceEpoch) / 1000).ceil();
    }
    return run['remainingSec'] is int ? run['remainingSec'] as int : 0;
  }

  void _persist({bool frozen = false}) {
    final stopped = _paused || frozen;
    unawaited(
      saveFocusRun({
        'minutes': widget.preset,
        'taskId': widget.taskId,
        'taskLabel': widget.taskLabel,
        'deadlineMs': stopped
            ? null
            : DateTime.now().millisecondsSinceEpoch + _remain * 1000,
        'remainingSec': stopped ? _remain : null,
      }),
    );
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _audioRequest++;
    _ticker?.cancel();
    unawaited(SoundFx.stopAmbience());
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _backgrounded = state != AppLifecycleState.resumed;
    _syncAmbience();
  }

  void _syncAmbience() {
    final request = ++_audioRequest;
    if (_ambience == null || _recording) {
      unawaited(SoundFx.stopAmbience());
    } else if (_paused || _exitOpen || _backgrounded) {
      unawaited(SoundFx.pauseAmbience());
    } else {
      unawaited(
        SoundFx.playAmbience(_ambience!, volume: _ambVolume).then((ok) {
          if (mounted && request == _audioRequest) {
            setState(() => _ambienceFailed = !ok);
          }
        }),
      );
    }
  }

  void _selectAmbience(AmbientSound? sound) {
    setState(() {
      _ambience = sound;
      _ambienceFailed = false;
    });
    SoundFx.lastAmbience = sound;
    _syncAmbience();
  }

  void _changeAmbienceVolume(double value) {
    setState(() => _ambVolume = value);
    SoundFx.lastAmbienceVolume = value;
    unawaited(SoundFx.setAmbienceVolume(value));
  }

  void _run() {
    _ticker = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (_remain > 1) {
        if (mounted) setState(() => _remain--);
      } else {
        timer.cancel();
        _ticker = null;
        if (mounted) _finish('completed');
      }
    });
  }

  int get _elapsedMin => ((widget.preset * 60 - _remain) / 60).floor();

  String get _remainLabel =>
      '${(_remain / 60).floor().toString().padLeft(2, '0')}:'
      '${(_remain % 60).toString().padLeft(2, '0')}';

  // ---- 背景环境音选择 ----

  static const _ambienceOptions = [
    (null, '无'),
    (AmbientSound.rain, '雨声'),
    (AmbientSound.waves, '海浪'),
    (AmbientSound.stream, '溪流'),
  ];

  Widget _ambienceSection() {
    return Column(
      children: [
        Text(
          '背景声',
          style: TextStyle(
            color: Colors.white70,
            fontSize: 12,
            letterSpacing: 2,
          ),
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          alignment: WrapAlignment.center,
          children: [
            for (final (sound, label) in _ambienceOptions)
              _ambienceChip(
                label,
                selected: _ambience == sound,
                onTap: () => _selectAmbience(sound),
              ),
          ],
        ),
        if (_ambience != null)
          SizedBox(
            width: 220,
            child: SliderTheme(
              data: SliderTheme.of(context).copyWith(
                trackHeight: 3,
                thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 7),
              ),
              child: Slider(
                value: _ambVolume,
                min: 0,
                max: 1,
                semanticFormatterCallback: (value) =>
                    '背景声音量 ${(value * 100).round()}%',
                activeColor: Colors.white,
                inactiveColor: Colors.white24,
                onChanged: _changeAmbienceVolume,
              ),
            ),
          ),
        if (_ambienceFailed)
          const Text(
            '背景声暂时无法播放，可点选重试',
            style: TextStyle(color: Colors.white70, fontSize: 12),
          ),
      ],
    );
  }

  Widget _ambienceChip(
    String label, {
    required bool selected,
    VoidCallback? onTap,
  }) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(20),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        curve: Curves.easeOutCubic,
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        decoration: BoxDecoration(
          color: selected ? Colors.white : Colors.white.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(
            color: selected ? Colors.transparent : Colors.white24,
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 13,
            color: selected ? forest : Colors.white70,
            fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
          ),
        ),
      ),
    );
  }

  Future<void> _finish(String status) async {
    if (_recording) return;
    _recording = true;
    _ticker?.cancel();
    _ticker = null;
    unawaited(clearFocusRun());
    unawaited(SoundFx.stopAmbience());
    // 不足 1 分钟的完成按放弃记录（后端要求完成至少 1 分钟）。
    if (status == 'completed' && _elapsedMin < 1) status = 'cancelled';
    final minutes = status == 'completed' ? widget.preset : _elapsedMin;
    String message;
    try {
      await widget.api.object(
        '/planning/focus',
        method: 'POST',
        body: {
          'minutes': minutes,
          'status': status,
          if (widget.taskId != null) 'task_id': widget.taskId,
        },
      );
      unawaited(
        SoundFx.play(
          status == 'completed' ? SoundEffect.focusDone : SoundEffect.tap,
        ),
      );
      message = status == 'completed' ? '专注完成，已写入时间线' : '已结束本次专注';
    } catch (e) {
      message = '专注已结束，但记录失败';
    }
    if (mounted) {
      notify(context, message);
      Navigator.of(context).pop();
    }
  }

  Future<void> _confirmExit() async {
    if (_exitOpen || _recording) return;
    _exitOpen = true;
    _syncAmbience();
    _ticker?.cancel();
    _ticker = null;
    // 面板打开期间倒计时是停的：先冻结记录，避免此时刷新丢掉这段进度。
    _persist(frozen: true);
    final action = await showAppBottomSheet<String>(
      context: context,
      builder: (context) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.play_arrow),
              title: const Text('继续专注'),
              onTap: () => Navigator.of(context).pop('resume'),
            ),
            ListTile(
              leading: const Icon(Icons.check_circle_outline),
              title: Text(
                _elapsedMin >= 1 ? '完成本次（$_elapsedMin 分钟）' : '完成本次（不足 1 分钟）',
              ),
              onTap: () => Navigator.of(context).pop('done'),
            ),
            ListTile(
              leading: const Icon(Icons.close, color: Colors.redAccent),
              title: const Text(
                '放弃',
                style: TextStyle(color: Colors.redAccent),
              ),
              onTap: () => Navigator.of(context).pop('giveup'),
            ),
          ],
        ),
      ),
    );
    if (!mounted) return;
    _exitOpen = false;
    switch (action) {
      case 'done':
        await _finish('completed');
      case 'giveup':
        await _finish('cancelled');
      default:
        setState(() {
          if (action == 'resume') _paused = false;
        });
        if (!_paused) _run();
        _persist();
        _syncAmbience();
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: false,
    onPopInvokedWithResult: (didPop, result) {
      if (didPop) return;
      if (!_recording) _confirmExit();
    },
    child: Scaffold(
      backgroundColor: forest,
      body: SafeArea(
        child: WatchLayout.of(context)
            ? _watchFocus()
            : Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  children: [
                    Row(
                      children: [
                        IconButton(
                          tooltip: '结束专注',
                          onPressed: _recording ? null : _confirmExit,
                          icon: const Icon(
                            Icons.arrow_back,
                            color: Colors.white,
                          ),
                        ),
                      ],
                    ),
                    Expanded(
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Text(
                            '正在专注',
                            style: TextStyle(
                              color: Colors.white70,
                              fontSize: 14,
                              letterSpacing: 2,
                            ),
                          ),
                          const SizedBox(height: 8),
                          Text(
                            widget.taskLabel,
                            maxLines: 2,
                            textAlign: TextAlign.center,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 20,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                          const SizedBox(height: 32),
                          // 每秒数字向上翻动一下，比硬切柔和。
                          AnimatedSwitcher(
                            duration: const Duration(milliseconds: 200),
                            transitionBuilder: (child, animation) =>
                                FadeTransition(
                                  opacity: animation,
                                  child: SlideTransition(
                                    position:
                                        Tween<Offset>(
                                          begin: const Offset(0, 0.16),
                                          end: Offset.zero,
                                        ).animate(
                                          CurvedAnimation(
                                            parent: animation,
                                            curve: Curves.easeOutCubic,
                                          ),
                                        ),
                                    child: child,
                                  ),
                                ),
                            child: Text(
                              _remainLabel,
                              key: ValueKey(_remain),
                              style: const TextStyle(
                                color: Colors.white,
                                fontSize: 72,
                                fontWeight: FontWeight.bold,
                                letterSpacing: 4,
                                fontFeatures: [FontFeature.tabularFigures()],
                              ),
                            ),
                          ),
                          const SizedBox(height: 28),
                          SizedBox(
                            width: 220,
                            child: ClipRRect(
                              borderRadius: BorderRadius.circular(4),
                              child: LinearProgressIndicator(
                                value: 1 - _remain / (widget.preset * 60),
                                minHeight: 8,
                                backgroundColor: Colors.white24,
                                valueColor: const AlwaysStoppedAnimation(
                                  Colors.white,
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(height: 24),
                          _ambienceSection(),
                        ],
                      ),
                    ),
                    Row(
                      children: [
                        Expanded(
                          child: FilledButton.tonal(
                            style: FilledButton.styleFrom(
                              backgroundColor: Colors.white24,
                              foregroundColor: Colors.white,
                            ),
                            onPressed: _recording ? null : _togglePause,
                            child: Text(_paused ? '继续' : '暂停'),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: OutlinedButton(
                            style: OutlinedButton.styleFrom(
                              foregroundColor: Colors.white,
                              side: const BorderSide(color: Colors.white38),
                            ),
                            onPressed: _recording
                                ? null
                                : () => _finish('cancelled'),
                            child: const Text('放弃'),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
      ),
    ),
  );
  void _togglePause() {
    setState(() => _paused = !_paused);
    if (_paused) {
      _ticker?.cancel();
      _ticker = null;
    } else {
      _run();
    }
    _persist();
    _syncAmbience();
  }

  Widget _watchFocus() => ListView(
    padding: const EdgeInsets.fromLTRB(10, 0, 10, 20),
    children: [
      Align(
        alignment: Alignment.centerLeft,
        child: IconButton(
          tooltip: '结束专注',
          onPressed: _recording ? null : _confirmExit,
          icon: const Icon(Icons.arrow_back, color: Colors.white),
        ),
      ),
      const Text(
        '正在专注',
        textAlign: TextAlign.center,
        style: TextStyle(color: Colors.white70),
      ),
      Text(
        widget.taskLabel,
        textAlign: TextAlign.center,
        style: const TextStyle(color: Colors.white),
      ),
      FittedBox(
        fit: BoxFit.scaleDown,
        child: Text(
          _remainLabel,
          style: const TextStyle(
            color: Colors.white,
            fontSize: 56,
            fontFeatures: [FontFeature.tabularFigures()],
          ),
        ),
      ),
      const SizedBox(height: 8),
      FilledButton.tonal(
        onPressed: _recording ? null : _togglePause,
        child: Text(_paused ? '继续' : '暂停'),
      ),
      const SizedBox(height: 8),
      OutlinedButton(
        style: OutlinedButton.styleFrom(foregroundColor: Colors.white),
        onPressed: _recording ? null : () => _finish('cancelled'),
        child: const Text('放弃'),
      ),
      _ambienceSection(),
    ],
  );
}

class _TaskEdit {
  const _TaskEdit({
    required this.title,
    required this.due,
    required this.minutes,
    required this.cancelled,
    this.listId,
    this.recurrence,
    this.focus = false,
  });
  final String title;
  final DateTime? due;
  final int? minutes;
  final bool cancelled;
  final String? listId;
  final String? recurrence;
  final bool focus;
}

class _EditDialog extends StatefulWidget {
  const _EditDialog({
    required this.task,
    required this.title,
    required this.minutes,
    required this.due,
    required this.lists,
    required this.api,
    this.onDesktopDiscussion,
    this.timezone = 'Asia/Shanghai',
  });
  final Task task;
  final String timezone;
  final TextEditingController title;
  final TextEditingController minutes;
  final DateTime? due;
  final List<TaskList> lists;
  final ApiClient api;
  final ValueChanged<String>? onDesktopDiscussion;
  @override
  State<_EditDialog> createState() => _EditDialogState();
}

class _EditDialogState extends State<_EditDialog> {
  late DateTime? _due = widget.due;
  late String _listId = widget.task.list_id ?? '';
  late String _repeat = widget.task.recurrence ?? '';
  List<Step> _steps = [];
  bool _stepsLoading = true;
  String? _stepError;
  final _stepInput = TextEditingController();

  @override
  void initState() {
    super.initState();
    _loadSteps();
  }

  @override
  void dispose() {
    _stepInput.dispose();
    super.dispose();
  }

  String get _stepsUrl => '/planning/tasks/${widget.task.id}/steps';

  Future<void> _loadSteps() async {
    setState(() => _stepsLoading = true);
    try {
      final detail = await widget.api.object(
        '/planning/tasks/${widget.task.id}',
      );
      if (!mounted) return;
      setState(() {
        _steps = (detail['steps'] as List)
            .map((v) => Step.fromJson(v as Map<String, dynamic>))
            .toList();
        _stepError = null;
      });
    } catch (e) {
      if (mounted) setState(() => _stepError = e.toString());
    } finally {
      if (mounted) setState(() => _stepsLoading = false);
    }
  }

  Future<void> _addStep() async {
    final text = _stepInput.text.trim();
    if (text.isEmpty) return;
    try {
      await widget.api.object(_stepsUrl, method: 'POST', body: {'title': text});
      _stepInput.clear();
      await _loadSteps();
    } catch (e) {
      if (mounted) setState(() => _stepError = e.toString());
    }
  }

  Future<void> _toggleStep(Step step) async {
    try {
      await widget.api.object(
        '$_stepsUrl/${step.id}',
        method: 'PATCH',
        body: {'completed': !step.completed},
      );
      await _loadSteps();
    } catch (e) {
      if (mounted) setState(() => _stepError = e.toString());
    }
  }

  Future<void> _deleteStep(Step step) async {
    try {
      await widget.api.object('$_stepsUrl/${step.id}', method: 'DELETE');
      await _loadSteps();
    } catch (e) {
      if (mounted) setState(() => _stepError = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    scrollable: true,
    backgroundColor: Colors.white,
    surfaceTintColor: Colors.transparent,
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
    titlePadding: const EdgeInsets.fromLTRB(20, 20, 20, 0),
    contentPadding: const EdgeInsets.fromLTRB(20, 14, 20, 20),
    actionsPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
    title: const Text(
      '待办详情',
      style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
    ),
    content: SizedBox(
      width: 340,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          FieldLabel('待办名称'),
          TextField(
            controller: widget.title,
            decoration: const InputDecoration(hintText: '要做点什么？'),
          ),
          const SizedBox(height: 8),
          FieldLabel('预计时长（分钟，选填）'),
          TextField(
            controller: widget.minutes,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(hintText: '例如 25'),
          ),
          const SizedBox(height: 8),
          if (widget.lists.isNotEmpty) ...[
            FieldLabel('所属清单'),
            DropdownMenu<String>(
              expandedInsets: EdgeInsets.zero,
              initialSelection: _listId,
              trailingIcon: const Icon(
                Icons.expand_more,
                size: 20,
                color: sage,
              ),
              selectedTrailingIcon: const Icon(
                Icons.expand_more,
                size: 20,
                color: sage,
              ),
              menuStyle: MenuStyle(
                backgroundColor: const WidgetStatePropertyAll(Colors.white),
                elevation: const WidgetStatePropertyAll(8),
                shape: const WidgetStatePropertyAll(
                  RoundedRectangleBorder(
                    borderRadius: BorderRadius.all(Radius.circular(12)),
                  ),
                ),
              ),
              dropdownMenuEntries: [
                const DropdownMenuEntry(value: '', label: '不归入清单'),
                for (final l in widget.lists)
                  DropdownMenuEntry(value: l.id, label: l.title),
              ],
              onSelected: (v) => setState(() => _listId = v ?? ''),
            ),
            const SizedBox(height: 8),
          ],
          FieldLabel('重复'),
          taskRecurrenceField(
            value: _repeat,
            onChanged: (v) => setState(() => _repeat = v ?? ''),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: Text(
                  _due == null
                      ? '未设置截止日期'
                      : '截止：${_due!.year}/${_due!.month}/${_due!.day} '
                            '${_due!.hour.toString().padLeft(2, '0')}:${_due!.minute.toString().padLeft(2, '0')}',
                  style: const TextStyle(fontSize: 13, color: sage),
                ),
              ),
              TextButton(
                onPressed: () async {
                  final picked = await showAppDatePicker(
                    context: context,
                    initialDate: _due ?? DateTime.now(),
                    firstDate: DateTime.now().subtract(
                      const Duration(days: 365 * 2),
                    ),
                    lastDate: DateTime.now().add(const Duration(days: 365 * 3)),
                  );
                  if (picked == null || !context.mounted) return;
                  final time = await showAppTimePicker(
                    context: context,
                    initialTime: TimeOfDay.fromDateTime(_due ?? DateTime.now()),
                  );
                  setState(() {
                    _due = DateTime(
                      picked.year,
                      picked.month,
                      picked.day,
                      time?.hour ?? 9,
                      time?.minute ?? 0,
                    );
                  });
                },
                child: Text(_due == null ? '截止日期' : '修改'),
              ),
              TextButton(
                onPressed: () => setState(() => _due = null),
                child: const Text('清除时间'),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            '子待办（${_steps.where((s) => s.completed).length}/${_steps.length}）',
            style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          if (_stepsLoading)
            const Padding(
              padding: EdgeInsets.all(8),
              child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
            ),
          if (_stepError != null)
            Text(
              _stepError!,
              style: const TextStyle(fontSize: 12, color: Colors.redAccent),
            ),
          for (final step in _steps)
            Container(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.fromLTRB(8, 4, 4, 4),
              decoration: BoxDecoration(
                color: const Color(0xfff7faf6),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Row(
                children: [
                  InkResponse(
                    onTap: () => _toggleStep(step),
                    radius: 18,
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 150),
                      width: 20,
                      height: 20,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: step.completed ? forest : Colors.transparent,
                        border: Border.all(
                          color: step.completed ? forest : sage,
                          width: 1.6,
                        ),
                      ),
                      child: step.completed
                          ? const Icon(
                              Icons.check,
                              size: 13,
                              color: Colors.white,
                            )
                          : null,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      step.title,
                      style: TextStyle(
                        fontSize: 13,
                        color: step.completed ? sage : ink,
                        decoration: step.completed
                            ? TextDecoration.lineThrough
                            : null,
                        decorationColor: sage,
                      ),
                    ),
                  ),
                  IconButton(
                    visualDensity: VisualDensity.compact,
                    iconSize: 16,
                    tooltip: '删除子待办',
                    onPressed: () => _deleteStep(step),
                    icon: const Icon(Icons.close_outlined, color: sage),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 4),
          TextField(
            controller: _stepInput,
            decoration: InputDecoration(
              hintText: '添加子待办，回车快速添加',
              isDense: true,
              suffixIcon: IconButton(
                visualDensity: VisualDensity.compact,
                onPressed: _stepInput.text.trim().isEmpty ? null : _addStep,
                icon: const Icon(
                  Icons.add_circle_outline,
                  size: 20,
                  color: forest,
                ),
              ),
            ),
            onSubmitted: (_) => _addStep(),
          ),
        ],
      ),
    ),
    actions: [
      TextButton.icon(
        onPressed: () async {
          final discussion = await openDesktopPage(
            context,
            widget.api,
            timezone: widget.timezone,
            todoId: widget.task.id,
            todoTitle: widget.task.title,
          );
          if (!context.mounted) return;
          Navigator.of(context).pop();
          if (discussion != null) widget.onDesktopDiscussion?.call(discussion);
        },
        icon: const Icon(Icons.desktop_windows_outlined, size: 17),
        label: const Text('桌面执行与报告'),
      ),

      TextButton.icon(
        onPressed: () => Navigator.of(context).pop(
          const _TaskEdit(
            title: '',
            due: null,
            minutes: null,
            cancelled: false,
            focus: true,
          ),
        ),
        icon: const Icon(Icons.timer_outlined, size: 18),
        label: const Text('专注'),
      ),
      TextButton(
        onPressed: () => Navigator.of(context).pop(
          const _TaskEdit(title: '', due: null, minutes: null, cancelled: true),
        ),
        child: const Text('取消计划', style: TextStyle(color: Colors.redAccent)),
      ),
      FilledButton(
        onPressed: () {
          final text = widget.title.text.trim();
          if (text.isEmpty) return;
          Navigator.of(context).pop(
            _TaskEdit(
              title: text,
              due: _due,
              minutes: int.tryParse(widget.minutes.text.trim()),
              cancelled: false,
              listId: _listId,
              recurrence: _repeat.isEmpty ? null : _repeat,
            ),
          );
        },
        child: const Text('保存'),
      ),
    ],
  );
}
