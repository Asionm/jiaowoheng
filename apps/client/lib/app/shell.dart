import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../features/agent/public.dart';
import '../features/desktop/public.dart';
import '../features/health/public.dart';
import '../features/planning/public.dart';
import '../features/journal/public.dart';
import '../features/recommendations/public.dart';
import '../shared/api/client.dart';
import '../shared/ui/components.dart';
import '../shared/ui/sound.dart';
import '../shared/dates.dart';
import 'start_location.dart';

class AppShell extends StatefulWidget {
  const AppShell({
    required this.api,
    required this.user,
    required this.onUpdate,
    required this.onLogout,
    this.startLocation = const AppStartLocation(),
    super.key,
  });
  final ApiClient api;
  final Profile user;
  final ValueChanged<Profile> onUpdate;
  final Future<void> Function() onLogout;
  final AppStartLocation startLocation;
  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  int _page = 0, _mineTab = 0, _mineReset = 0;
  int _planningRefresh = 0;
  DateTime? _mineDay;
  final _visited = <int>{0};
  Timer? _desktopPoll;
  Overview? _today;
  int? _overdue; // 底部导航「计划」的角标条数，null 表示还没取到
  late final _agent = AgentController(widget.api, userId: widget.user.id);

  static const _pageLabels = ['你的日常', '时间安排', '身体状态', '生活回顾'];

  @override
  void initState() {
    super.initState();
    _page = widget.startLocation.phoneIndex;
    _visited.add(_page);
    _agent.onClientAction = _applyAgentAction;
    _agent.load();
    _desktopPoll = Timer.periodic(const Duration(seconds: 15), (_) {
      if (_page == 0 &&
          !_agent.busy &&
          WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
        unawaited(_agent.refreshDesktopTasks());
      }
    });
    _loadToday();
    unawaited(_refreshOverdue());
    unawaited(_resumeFocusRun());
  }

  /// 刷新页面（或进程被回收）不该抹掉一次正在跑的专注：把剩下的时间接回来继续。
  /// 超过 10 分钟才重新打开，说明那次专注其实没有继续，不补记成完成过的记录。
  Future<void> _resumeFocusRun() async {
    await WidgetsBinding.instance.endOfFrame;
    final run = await readFocusRun();
    if (run == null || !mounted) return;
    final remaining = run['deadlineMs'] is int
        ? ((run['deadlineMs'] as int) -
                  DateTime.now().millisecondsSinceEpoch) ~/
              1000
        : run['remainingSec'] is int
        ? run['remainingSec'] as int
        : 0;
    if (remaining < -600) {
      await clearFocusRun();
      return;
    }
    await openFocusSession(
      context,
      widget.api,
      minutes: run['minutes'] is int ? run['minutes'] as int : 25,
      taskId: run['taskId'] as String?,
      taskLabel: (run['taskLabel'] ?? '自由专注') as String,
      resume: run,
    );
    if (mounted) await _loadToday();
  }

  @override
  void didUpdateWidget(AppShell oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.user != widget.user) {
      unawaited(_loadToday());
      unawaited(_refreshOverdue());
    }
  }

  /// 角标只关心"有几件事已经过期"，和计划页右上角同一个接口、同一个数字。
  Future<void> _refreshOverdue() async {
    final overdue = await loadOverdueCount(widget.api);
    if (mounted && overdue != null && overdue != _overdue) {
      setState(() => _overdue = overdue);
    }
  }

  /// 逾期红点压在图标右上角，不进计划页也能看见；清零就不再画。
  Widget _urgentBadge(Widget icon) => _overdue == null || _overdue == 0
      ? icon
      : Badge.count(
          count: _overdue!,
          maxCount: 99,
          backgroundColor: Colors.redAccent,
          textColor: Colors.white,
          child: icon,
        );

  /// 头部今日状态：只读真实记录，失败时静默保留日期。
  Future<void> _loadToday() async {
    try {
      final day = dayKey(userNow(widget.user.timezone));
      final value = Overview.fromJson(
        await widget.api.object('/journal/overview?day=$day'),
      );
      if (mounted) setState(() => _today = value);
    } catch (_) {}
  }

  @override
  void dispose() {
    _agent.dispose();
    _desktopPoll?.cancel();
    super.dispose();
  }

  void _navigate(int page) {
    FocusScope.of(context).unfocus();
    if (page != _page) unawaited(SoundFx.play(SoundEffect.tap));
    setState(() {
      _page = page;
      _visited.add(page);
    });
  }

  void _discussDesktop(String text) {
    _navigate(0);
    _agent.discussDesktopReport(text);
  }

  Future<void> _applyAgentAction(Map<String, dynamic> result) async {
    if (result['client_action'] == 'open_desktop' ||
        result['client_action'] == 'open_desktop_task') {
      final discussion = result['task_id'] is String
          ? await openTaskDetail(
              context,
              widget.api,
              taskId: result['task_id'] as String,
              timezone: widget.user.timezone,
            )
          : await openDesktopPage(
              context,
              widget.api,
              timezone: widget.user.timezone,
            );
      if (mounted) {
        if (discussion != null) {
          _navigate(0);
          _agent.discussDesktopReport(discussion);
        }
        await _agent.refreshActions();
        await _loadToday();
      }
      return;
    }
    if (!mounted) return;
    if (result['client_action'] == 'start_focus') {
      _navigate(1);
      await openFocusSession(
        context,
        widget.api,
        minutes: result['minutes'] as int,
        taskId: result['task_id'] as String?,
        taskLabel: (result['task_label'] ?? '自由专注') as String,
      );
      if (mounted) await _loadToday();
      return;
    } else if (result['client_action'] == 'open_page') {
      final page = result['page'];
      if (page == 'planning') {
        if (result['view'] == 'discover') {
          _navigate(1);
          await Navigator.push<void>(
            context,
            MaterialPageRoute(
              builder: (_) => DiscoveryPage(
                api: widget.api,
                templateId: result['template_id'] as String?,
                onAdopted: () {
                  setState(() {
                    _planningRefresh++;
                    _mineReset++;
                  });
                  _loadToday();
                },
              ),
            ),
          );
          return;
        }
      }
      if (page == 'settings' || page == 'journal') {
        setState(() {
          _mineTab = page == 'settings'
              ? 2
              : (result['view'] == 'week' ? 1 : 0);
          if (result['day'] case final String day) {
            _mineDay = DateTime.tryParse(day);
            _mineReset++;
          }
        });
      }
      _navigate(switch (page) {
        'health' => 2,
        'planning' => 1,
        'journal' || 'settings' => 3,
        _ => 0,
      });
      notify(context, '页面已打开');
      return;
    }
    if (!mounted) return;
    setState(() {
      _planningRefresh++;
      _mineReset++;
    });
    final user = Profile.fromJson(await widget.api.object('/me'));
    if (mounted) widget.onUpdate(user);
    if (mounted) {
      notify(context, result.containsKey('client_action') ? '操作已打开' : '已保存到应用');
    }
  }

  Widget _pages() => IndexedStack(
    index: _page,
    children: [
      for (var i = 0; i < 4; i++)
        if (!_visited.contains(i))
          const SizedBox.shrink()
        else
          TickerMode(
            enabled: _page == i,
            child: ExcludeFocus(
              excluding: _page != i,
              child: _PageEntrance(
                key: ValueKey('page-entrance-$i'),
                active: _page == i,
                child: switch (i) {
                  0 => AgentPage(
                    controller: _agent,
                    active: _page == i,
                    timezone: widget.user.timezone,
                    navigate: _navigate,
                    discover: () => _applyAgentAction({
                      'client_action': 'open_page',
                      'page': 'planning',
                      'view': 'discover',
                    }),
                  ),
                  1 => PlanningPage(
                    preferAllTasks: widget.startLocation.allTasks,
                    userId: widget.user.id,
                    onDesktopDiscussion: _discussDesktop,
                    api: widget.api,
                    timezone: widget.user.timezone,
                    active: _page == i,
                    refreshToken: _planningRefresh,
                    onChanged: () {
                      setState(() => _mineReset++);
                      _loadToday();
                    },
                    onOverdueChanged: (overdue) {
                      if (mounted && _overdue != overdue) {
                        setState(() => _overdue = overdue);
                      }
                    },
                  ),
                  2 => HealthPage(
                    api: widget.api,
                    visible: widget.user.preferences.health_visible,
                    active: _page == i,
                    navigate: _navigate,
                  ),
                  _ => MinePage(
                    onDesktopDiscussion: _discussDesktop,
                    api: widget.api,
                    user: widget.user,
                    active: _page == i,
                    tab: _mineTab,
                    resetToken: _mineReset,
                    day: _mineDay,
                    onTabChanged: (tab) => setState(() => _mineTab = tab),
                    onUpdate: widget.onUpdate,
                    onDataChanged: _loadToday,
                    onLogout: () async {
                      await _agent.clearDraft();
                      await widget.onLogout();
                    },
                  ),
                },
              ),
            ),
          ),
    ],
  );
  @override
  Widget build(BuildContext context) {
    final wide = MediaQuery.sizeOf(context).width >= 1000;
    final compact = MediaQuery.sizeOf(context).width < 400;
    final keyboard = MediaQuery.viewInsetsOf(context).bottom > 0;
    final textScaler = MediaQuery.textScalerOf(context);
    final largeText = textScaler.scale(14) / 14 > 1.2;
    final simpleHeader = compact || largeText;
    final now = userNow(widget.user.timezone);
    const weekdays = ['一', '二', '三', '四', '五', '六', '日'];
    return PopScope(
      canPop: _page == 0,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop) _navigate(0);
      },
      child: Scaffold(
        appBar: AppBar(
          toolbarHeight: 64,
          title: ConstrainedBox(
            constraints: BoxConstraints(maxWidth: simpleHeader ? 150 : 260),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const BrandLogo(size: 36),
                const SizedBox(width: 10),
                Flexible(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        '交我衡',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                          height: 1.1,
                        ),
                      ),
                      if (widget.user.data_origin == 'simulated')
                        const Text(
                          '随机演示数据',
                          style: TextStyle(fontSize: 11, color: muted),
                        )
                      else if (!simpleHeader)
                        Text(
                          _pageLabels[_page],
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            fontSize: 11,
                            color: sage,
                            height: 1.4,
                          ),
                        ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          actions: [
            Padding(
              padding: const EdgeInsets.only(right: 16),
              child: InkWell(
                // 头部日期即入口：从任何页面一键回到当天回顾。
                onTap: () {
                  _mineTab = 0;
                  _mineDay = null;
                  _mineReset++;
                  _navigate(3);
                  unawaited(_loadToday());
                },
                borderRadius: BorderRadius.circular(20),
                child: Container(
                  padding: EdgeInsets.symmetric(
                    horizontal: simpleHeader ? 9 : 12,
                    vertical: 7,
                  ),
                  decoration: BoxDecoration(
                    color: mint,
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const Icon(Icons.today_outlined, size: 15, color: forest),
                      const SizedBox(width: 6),
                      Text(
                        simpleHeader
                            ? '${now.month}/${now.day}'
                            : '${now.month}/${now.day} 周${weekdays[now.weekday - 1]}',
                        style: const TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                          color: forest,
                        ),
                      ),
                      if (!simpleHeader) ...[
                        const SizedBox(width: 6),
                        Text(
                          _today == null ? '· · ·' : '${_today!.day_total} 条',
                          style: const TextStyle(fontSize: 11, color: sage),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
          ],
          // 头部不画分隔条：所在区域由底部导航表达就够了。
          backgroundColor: canvas,
          scrolledUnderElevation: 0,
          centerTitle: false,
        ),
        body: SafeArea(
          top: false,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (wide) ...[
                NavigationRail(
                  selectedIndex: _page,
                  onDestinationSelected: _navigate,
                  backgroundColor: canvas,
                  indicatorColor: mint,
                  labelType: NavigationRailLabelType.all,
                  destinations: [
                    const NavigationRailDestination(
                      icon: Icon(Icons.auto_awesome_outlined),
                      selectedIcon: Icon(Icons.auto_awesome),
                      label: Text('Agent'),
                    ),
                    NavigationRailDestination(
                      icon: _urgentBadge(
                        const Icon(Icons.calendar_today_outlined),
                      ),
                      selectedIcon: _urgentBadge(
                        const Icon(Icons.calendar_today),
                      ),
                      label: const Text('计划'),
                    ),
                    const NavigationRailDestination(
                      icon: Icon(Icons.favorite_outline),
                      selectedIcon: Icon(Icons.favorite),
                      label: Text('健康'),
                    ),
                    const NavigationRailDestination(
                      icon: Icon(Icons.person_outline),
                      selectedIcon: Icon(Icons.person),
                      label: Text('我的'),
                    ),
                  ],
                ),
                const VerticalDivider(width: 1),
              ],
              Expanded(
                child: Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 800),
                    child: Column(
                      children: [
                        Expanded(child: _pages()),
                        AgentComposer(
                          controller: _agent,
                          onSend: () {
                            _navigate(0);
                            _agent.send();
                          },
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
        bottomNavigationBar: wide || keyboard
            ? null
            : NavigationBar(
                selectedIndex: _page,
                onDestinationSelected: (page) {
                  FocusScope.of(context).unfocus();
                  _navigate(page);
                },
                backgroundColor: Colors.white,
                indicatorColor: mint,
                destinations: [
                  const NavigationDestination(
                    icon: Icon(Icons.auto_awesome_outlined),
                    selectedIcon: Icon(Icons.auto_awesome),
                    label: 'Agent',
                  ),
                  NavigationDestination(
                    icon: _urgentBadge(
                      const Icon(Icons.calendar_today_outlined),
                    ),
                    selectedIcon: _urgentBadge(
                      const Icon(Icons.calendar_today),
                    ),
                    label: '计划',
                  ),
                  const NavigationDestination(
                    icon: Icon(Icons.favorite_outline),
                    selectedIcon: Icon(Icons.favorite),
                    label: '健康',
                  ),
                  const NavigationDestination(
                    icon: Icon(Icons.person_outline),
                    selectedIcon: Icon(Icons.person),
                    label: '我的',
                  ),
                ],
              ),
      ),
    );
  }
}

/// 页面切换动画：成为当前页时淡入并轻微上移（260ms easeOutCubic）。
///
/// IndexedStack 保状态，动画只在「变为当前页」那一刻触发一次，
/// 不会干扰页面内部滚动位置与输入焦点。
class _PageEntrance extends StatefulWidget {
  const _PageEntrance({required this.active, required this.child, super.key});
  final bool active;
  final Widget child;
  @override
  State<_PageEntrance> createState() => _PageEntranceState();
}

class _PageEntranceState extends State<_PageEntrance>
    with SingleTickerProviderStateMixin {
  late final _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 260),
    // The first mounted page must be visible before any tab switch occurs.
    value: 1,
  );
  late final _fade = CurvedAnimation(
    parent: _controller,
    curve: Curves.easeOutCubic,
  );

  @override
  void didUpdateWidget(_PageEntrance oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.active && !oldWidget.active) {
      _controller.forward(from: 0);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: _fade,
    builder: (context, child) => Opacity(
      opacity: _fade.value,
      child: Transform.translate(
        offset: Offset(0, (1 - _fade.value) * 10),
        child: child,
      ),
    ),
    child: widget.child,
  );
}
