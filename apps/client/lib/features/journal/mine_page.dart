import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/dates.dart';
import '../../shared/ui/components.dart';
import '../../shared/ui/sound.dart';
import '../about/public.dart';
import '../desktop/public.dart';
import '../distribution/public.dart';
import '../identity/public.dart';
import '../agent/public.dart';
import '../integrations/public.dart';
import '../life_capture/public.dart';
import 'review_charts.dart';

class MinePage extends StatefulWidget {
  const MinePage({
    required this.api,
    required this.user,
    required this.onUpdate,
    required this.onLogout,
    this.active = true,
    this.tab = 0,
    this.resetToken = 0,
    this.day,
    this.onTabChanged,
    this.onDataChanged,
    this.onDesktopDiscussion,
    super.key,
  });
  final ApiClient api;
  final bool active;
  final int tab;
  final int resetToken;
  final DateTime? day;
  final ValueChanged<int>? onTabChanged;
  final VoidCallback? onDataChanged;
  final ValueChanged<String>? onDesktopDiscussion;
  final Profile user;
  final ValueChanged<Profile> onUpdate;
  final Future<void> Function() onLogout;
  @override
  State<MinePage> createState() => _MinePageState();
}

class _MinePageState extends State<MinePage> {
  late DateTime _day;
  int _tab = 0, _generation = 0;
  // 由 shell 的头部日期入口驱动：置 0 即回到当天回顾。
  Overview? _data;
  WeekOverview? _week;
  String? _error;
  bool _loading = true, _saving = false;
  List<SavedReport> _reports = [];
  final _scroll = ScrollController();
  @override
  void initState() {
    super.initState();
    _tab = widget.tab;
    _day = widget.day ?? userNow(widget.user.timezone);
    _load();
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(MinePage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.resetToken != oldWidget.resetToken) {
      // 头部日期入口：回到当天并重新取数。
      setState(() {
        _tab = widget.tab;
        _day = widget.day ?? userNow(widget.user.timezone);
      });
      _scroll.jumpTo(0);
      _load();
    } else if (widget.tab != oldWidget.tab) {
      // 页签由用户点击切换时，onSelected 已经取过数。
      setState(() => _tab = widget.tab);
    } else if ((!oldWidget.active && widget.active) ||
        oldWidget.user != widget.user) {
      _load();
    }
  }

  Future<void> _load() async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final reports = (await widget.api.list(
        '/journal/reports?limit=20&day=${dayKey(_day)}',
      )).map((v) => SavedReport.fromJson(v as Map<String, dynamic>)).toList();
      if (_tab == 1) {
        // 周回顾：按自然周（周一至周日）取数。
        final value = WeekOverview.fromJson(
          await widget.api.object('/journal/week?day=${dayKey(_day)}'),
        );
        if (mounted && generation == _generation) {
          setState(() {
            _week = value;
            _reports = reports;
          });
        }
      } else {
        final value = Overview.fromJson(
          await widget.api.object('/journal/overview?day=${dayKey(_day)}'),
        );
        if (mounted && generation == _generation) {
          setState(() {
            _data = value;
            _reports = reports;
          });
        }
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

  void _shift(int count) {
    _day = DateTime(_day.year, _day.month, _day.day + count);
    _load();
  }

  SavedReport? get _selectedDiary {
    for (final report in _reports) {
      final matches = _tab == 1
          ? report.report_type == 'natural_week' &&
                report.period_start == dayKey(_weekStart(_day))
          : report.report_type == 'daily' &&
                report.period_start == dayKey(_day);
      if (matches && report.content['diary'] is String) return report;
    }
    return null;
  }

  Widget _diary(SavedReport report) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 14),
    child: Surface(
      color: mint,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            (report.content['headline'] ?? '生活回顾') as String,
            style: const TextStyle(
              fontSize: 20,
              fontWeight: FontWeight.bold,
              height: 1.5,
            ),
          ),
          const SizedBox(height: 12),
          SelectableText(
            report.content['diary'] as String,
            style: const TextStyle(fontSize: 15, height: 1.9),
          ),
          if (report.content['next_step'] case final String next)
            if (next.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Text('可以试试：$next', style: const TextStyle(height: 1.7)),
              ),
          const SizedBox(height: 10),
          const Text(
            'AI 根据已授权的真实记录整理，可回查下方时间线',
            style: TextStyle(color: muted, fontSize: 12),
          ),
        ],
      ),
    ),
  );

  /// 自然周的周一（Dart weekday：周一=1…周日=7）。
  DateTime _weekStart(DateTime day) =>
      DateTime(day.year, day.month, day.day - day.weekday + 1);

  DateTime _weekEnd(DateTime day) =>
      _weekStart(day).add(const Duration(days: 6));

  void _shiftWeek(int weeks) {
    _day = _day.add(Duration(days: 7 * weeks));
    _load();
  }

  Future<void> _pickDate() async {
    final date = await showAppDatePicker(
      context: context,
      initialDate: _day,
      firstDate: DateTime(2000),
      lastDate: DateTime(2100),
    );
    if (date != null && mounted) {
      _day = date;
      _load();
    }
  }

  Future<void> _report() async {
    setState(() => _saving = true);
    try {
      final report = SavedReport.fromJson(
        await widget.api.object(
          '/journal/reports?kind=${_tab == 1 ? 'natural_week' : 'daily'}&day=${dayKey(_day)}&refresh=true',
          method: 'POST',
          timeout: const Duration(minutes: 3),
        ),
      );
      if (mounted) {
        unawaited(SoundFx.play(SoundEffect.success));
        notify(
          context,
          report.content['method'] == 'model_diary_v1'
              ? '回顾已生成并保存'
              : (report.content['generation_note'] ?? '事实小结已保存，可稍后重试生成日记')
                    as String,
        );
      }
      await _load();
    } catch (e) {
      if (mounted) notify(context, e.toString());
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
    onRefresh: _load,
    child: ListView(
      controller: _scroll,
      physics: const AlwaysScrollableScrollPhysics(),
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'MY LIFE · REFLECTION',
          style: TextStyle(
            color: sage,
            letterSpacing: 1.4,
            fontSize: 11,
            fontWeight: FontWeight.bold,
          ),
        ),
        const SizedBox(height: 18),
        Row(
          children: [
            CircleAvatar(
              backgroundColor: mint,
              child: Text(
                widget.user.display_name.isEmpty
                    ? '我'
                    : widget.user.display_name.characters.first,
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    widget.user.display_name,
                    style: const TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  Text(
                    widget.user.timezone,
                    style: const TextStyle(color: sage, fontSize: 12),
                  ),
                ],
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        PortraitSummary(api: widget.api, refreshToken: _generation),
        const SizedBox(height: 20),
        PageTabs(
          labels: const ['每日时光', '周回顾', '设置'],
          selected: _tab,
          onSelected: (value) {
            if (value == _tab) return;
            _scroll.jumpTo(0);
            setState(() => _tab = value);
            widget.onTabChanged?.call(value);
            _load();
          },
        ),
        const SizedBox(height: 18),
        // 三个页签内容切换时淡入 + 轻微上滑。
        AnimatedSwitcher(
          duration: const Duration(milliseconds: 240),
          switchInCurve: Curves.easeOutCubic,
          transitionBuilder: (child, animation) => FadeTransition(
            opacity: animation,
            child: SlideTransition(
              position: Tween<Offset>(
                begin: const Offset(0, 0.03),
                end: Offset.zero,
              ).animate(animation),
              child: child,
            ),
          ),
          child: KeyedSubtree(
            key: ValueKey(_tab),
            child: _tab == 2
                ? _Settings(
                    user: widget.user,
                    api: IdentityApi(widget.api),
                    onDesktopDiscussion: widget.onDesktopDiscussion,
                    onUpdate: widget.onUpdate,
                    onLogout: widget.onLogout,
                    onDataChanged: () {
                      _load();
                      widget.onDataChanged?.call();
                    },
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (_tab == 0)
                        Wrap(
                          crossAxisAlignment: WrapCrossAlignment.center,
                          spacing: 4,
                          children: [
                            IconButton(
                              tooltip: '前一天',
                              onPressed: () => _shift(-1),
                              icon: const Icon(Icons.chevron_left),
                            ),
                            TextButton(
                              onPressed: _pickDate,
                              child: Text(dayKey(_day)),
                            ),
                            IconButton(
                              tooltip: '后一天',
                              onPressed: () => _shift(1),
                              icon: const Icon(Icons.chevron_right),
                            ),
                            TextButton(
                              onPressed: () {
                                _day = userNow(widget.user.timezone);
                                _load();
                              },
                              child: const Text('今天'),
                            ),
                          ],
                        )
                      else
                        // 周回顾以周为单位切换：上一周 / 周区间 / 下一周 / 本周。
                        Wrap(
                          crossAxisAlignment: WrapCrossAlignment.center,
                          spacing: 4,
                          children: [
                            IconButton(
                              tooltip: '上一周',
                              onPressed: () => _shiftWeek(-1),
                              icon: const Icon(Icons.chevron_left),
                            ),
                            TextButton(
                              onPressed: _pickDate,
                              child: Text(
                                '${dayKey(_weekStart(_day)).substring(5)} - '
                                '${dayKey(_weekEnd(_day)).substring(5)}',
                              ),
                            ),
                            IconButton(
                              tooltip: '下一周',
                              onPressed: () => _shiftWeek(1),
                              icon: const Icon(Icons.chevron_right),
                            ),
                            TextButton(
                              onPressed: () {
                                _day = userNow(widget.user.timezone);
                                _load();
                              },
                              child: const Text('本周'),
                            ),
                          ],
                        ),
                      if (!_loading)
                        if (_selectedDiary case final SavedReport report)
                          _diary(report),
                      if (_loading && _data == null && _week == null)
                        const Padding(
                          padding: EdgeInsets.all(30),
                          child: Center(child: CircularProgressIndicator()),
                        )
                      else if (_error != null)
                        ErrorNotice(_error!, retry: _load)
                      else if (_tab == 0 && _data != null) ...[
                        Surface(
                          color: mint,
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text(
                                '✦ DAILY JOURNAL',
                                style: TextStyle(fontSize: 11, color: sage),
                              ),
                              const SizedBox(height: 10),
                              Text(
                                _data!.day_summary,
                                style: const TextStyle(height: 1.8),
                              ),
                              const SizedBox(height: 8),
                              const Text(
                                '根据已保存的记录整理，不推断未记录的生活。',
                                style: TextStyle(fontSize: 12, color: sage),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(height: 14),
                        const Text(
                          '当天记录',
                          style: TextStyle(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 8),
                        Surface(
                          child: Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 4,
                              vertical: 14,
                            ),
                            child: Row(
                              children: [
                                _statCell('全部', _data!.day_total),
                                _statDivider(),
                                _statCell('健康', _data!.day_health),
                                _statDivider(),
                                _statCell('计划', _data!.day_planning),
                                _statDivider(),
                                _statCell('完成事件', _data!.day_completed),
                              ],
                            ),
                          ),
                        ),
                        const SizedBox(height: 18),
                        const Text(
                          '当天健康',
                          style: TextStyle(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 8),
                        _healthCard(_data!.health_digest, weekly: false),
                        const SizedBox(height: 18),
                        _dayRhythmChart(_data!),
                        const SizedBox(height: 14),
                        _dayHealthDonut(_data!.health_digest),
                        const SizedBox(height: 18),
                        const Text(
                          '这一天的时间线',
                          style: TextStyle(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 12),
                        if (_data!.timeline.isEmpty)
                          const EmptyState(
                            icon: Icons.auto_stories_outlined,
                            title: '这一天，等待你的记录',
                            message: '在健康或计划中记录后，会在这里串成时间线。',
                          )
                        else
                          _Timeline(
                            events: _data!.timeline,
                            timezone: _data!.timezone,
                          ),
                      ] else if (_tab == 1 && _week != null)
                        ..._weekContent(_week!),
                      const SizedBox(height: 14),
                      OutlinedButton(
                        onPressed: _saving ? null : _report,
                        child: Text(
                          _saving
                              ? '正在整理这段生活…'
                              : (_tab == 1 ? '生成 / 更新这周的周记' : '生成 / 更新这天的日记'),
                        ),
                      ),
                      if (_reports.any(
                        (r) => _tab == 1
                            ? (r.report_type == 'weekly' ||
                                  r.report_type == 'natural_week')
                            : r.report_type == 'daily',
                      )) ...[
                        const SizedBox(height: 22),
                        Text(
                          _tab == 1 ? '已保存的周报' : '已保存的日报',
                          style: const TextStyle(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 8),
                        for (final report in _reports.where(
                          (r) => _tab == 1
                              ? r.report_type == 'weekly' ||
                                    r.report_type == 'natural_week'
                              : r.report_type == 'daily',
                        ))
                          Padding(
                            padding: const EdgeInsets.only(bottom: 10),
                            child: Surface(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    _reportTitle(report),
                                    style: const TextStyle(
                                      fontSize: 13,
                                      fontWeight: FontWeight.w700,
                                      color: forest,
                                    ),
                                  ),
                                  const SizedBox(height: 6),
                                  Text(
                                    (report.content['headline'] ??
                                            report.content['summary'] ??
                                            '')
                                        as String,
                                    style: const TextStyle(
                                      fontSize: 13,
                                      height: 1.7,
                                    ),
                                  ),
                                  const SizedBox(height: 4),
                                  if (report.id != _selectedDiary?.id)
                                    if (report.content['diary']
                                        case final String diary) ...[
                                      const SizedBox(height: 10),
                                      SelectableText(
                                        diary,
                                        style: const TextStyle(
                                          fontSize: 15,
                                          height: 1.9,
                                        ),
                                      ),
                                      if (report.content['next_step']
                                          case final String next)
                                        if (next.isNotEmpty)
                                          Padding(
                                            padding: const EdgeInsets.only(
                                              top: 12,
                                            ),
                                            child: Text(
                                              '可以试试：$next',
                                              style: const TextStyle(
                                                height: 1.7,
                                              ),
                                            ),
                                          ),
                                    ] else if (report.content['generation_note']
                                        case final String note)
                                      Padding(
                                        padding: const EdgeInsets.only(top: 8),
                                        child: Text(
                                          note,
                                          style: const TextStyle(
                                            color: muted,
                                            height: 1.7,
                                          ),
                                        ),
                                      ),
                                  const SizedBox(height: 8),
                                  Text(
                                    '更新于 '
                                    '${_reportTime(report)}'
                                    ' · ${report.content['method'] == 'model_diary_v1' ? 'AI 根据已授权记录整理' : '事实小结'}',
                                    style: const TextStyle(
                                      fontSize: 11,
                                      color: muted,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                      ],
                    ],
                  ),
          ),
        ),
      ],
    ),
  );
}

String _reportTitle(SavedReport report) {
  String fmt(DateTime d) => '${d.month}/${d.day}';
  final start = DateTime.tryParse(report.period_start);
  final end = DateTime.tryParse(report.period_end);
  if (start == null || end == null) return '回顾';
  // 自然周（周一至周日）与"近七天回顾"（滚动 7 天）是两种口径，明确命名。
  return switch (report.report_type) {
    'natural_week' => '自然周回顾 · ${fmt(start)} - ${fmt(end)}',
    'weekly' => '近七天回顾 · ${fmt(start)} - ${fmt(end)}',
    _ => '日报 · ${fmt(start)}',
  };
}

String _reportTime(SavedReport report) {
  final at = DateTime.tryParse(report.generated_at);
  if (at == null) return '';
  return '${at.month}/${at.day} ${at.hour.toString().padLeft(2, '0')}:'
      '${at.minute.toString().padLeft(2, '0')}';
}

/// 统计条里的单个指标：大数字 + 小标签。
Widget _statCell(String label, int value) => Expanded(
  child: Column(
    children: [
      Text(
        '$value',
        style: const TextStyle(
          fontSize: 20,
          fontWeight: FontWeight.w700,
          color: forest,
          height: 1.1,
        ),
      ),
      const SizedBox(height: 3),
      Text(label, style: const TextStyle(fontSize: 12, color: muted)),
    ],
  ),
);

Widget _statDivider() => Container(width: 1, height: 30, color: line);

const _weekdayNames = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

List<String> _chartLabels(List<DayPoint> days, {bool weekdays = false}) =>
    weekdays
    ? _weekdayNames
    : [for (final day in days) day.date.substring(5).replaceFirst('-', '/')];

/// 七天记录节奏：堆叠柱状图 + 图例（日报/周报共用）。
Widget _rhythmChart(List<DayPoint> days) => Surface(
  child: Padding(
    padding: const EdgeInsets.fromLTRB(12, 14, 12, 12),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            const Icon(Icons.bar_chart_rounded, size: 16, color: forest),
            const SizedBox(width: 8),
            const Text(
              '本周记录节奏',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
            ),
          ],
        ),
        const SizedBox(height: 12),
        ReviewStackedBars(
          days: days,
          labels: _chartLabels(days, weekdays: true),
        ),
        const SizedBox(height: 6),
        const ReviewLegend([
          (color: reviewHealthColor, label: '健康'),
          (color: reviewPlanColor, label: '计划'),
          (color: reviewOtherColor, label: '其他'),
        ]),
      ],
    ),
  ),
);

/// 周报健康趋势：运动分钟与睡眠小时。
Widget _healthTrendChart(List<DayPoint> days) => Surface(
  child: Padding(
    padding: const EdgeInsets.fromLTRB(12, 14, 12, 10),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            const Icon(Icons.show_chart_rounded, size: 16, color: forest),
            const SizedBox(width: 8),
            const Text(
              '本周健康趋势',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
            ),
          ],
        ),
        const SizedBox(height: 4),
        const Text(
          '按天汇总真实记录；没有记录的日期留空，不补零。',
          style: TextStyle(fontSize: 11, color: muted),
        ),
        const SizedBox(height: 10),
        ReviewTrendLine(
          days: days,
          labels: _chartLabels(days, weekdays: true),
          metric: ReviewTrendMetric.exercise,
        ),
        const SizedBox(height: 14),
        ReviewTrendLine(
          days: days,
          labels: _chartLabels(days, weekdays: true),
          metric: ReviewTrendMetric.sleep,
        ),
      ],
    ),
  ),
);

/// 记录构成环图卡片。
Widget _compositionCard(WeekOverview week) => Surface(
  child: Padding(
    padding: const EdgeInsets.fromLTRB(12, 14, 12, 12),
    child: Column(
      children: [
        const Row(
          children: [
            Icon(Icons.donut_large_rounded, size: 16, color: forest),
            SizedBox(width: 8),
            Text(
              '记录构成',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
            ),
          ],
        ),
        ReviewDonut(
          slices: [
            (value: week.health, color: reviewHealthColor, label: '健康'),
            (value: week.planning, color: reviewPlanColor, label: '计划'),
            (value: week.other, color: reviewOtherColor, label: '其他'),
          ],
        ),
      ],
    ),
  ),
);

/// 当天记录按小时分桶：只画有记录的最早到最晚时段，中间空白小时保留为 0。
List<DayPoint> _hourPoints(Overview data) {
  final buckets = <int, List<int>>{};
  for (final event in data.timeline) {
    final hour = int.tryParse(
      clockLabel(event.occurred_at, data.timezone).substring(0, 2),
    );
    if (hour == null) continue;
    final bucket = buckets.putIfAbsent(hour, () => [0, 0, 0]);
    switch (event.source_module) {
      case 'health':
        bucket[0]++;
      case 'planning':
        bucket[1]++;
      default:
        bucket[2]++;
    }
  }
  if (buckets.isEmpty) return [];
  final hours = buckets.keys.toList()..sort();
  return [
    for (var hour = hours.first; hour <= hours.last; hour++)
      DayPoint(
        date: '${hour.toString().padLeft(2, '0')}:00',
        health: buckets[hour]?[0] ?? 0,
        planning: buckets[hour]?[1] ?? 0,
        other: buckets[hour]?[2] ?? 0,
        exercise_minutes: 0,
        energy_kcal: 0,
        sleep_hours: null,
      ),
  ];
}

/// 日报专用：当天按小时的记录节奏。
Widget _dayRhythmChart(Overview data) {
  final points = _hourPoints(data);
  if (points.isEmpty) {
    return const SizedBox.shrink();
  }
  return Surface(
    child: Padding(
      padding: const EdgeInsets.fromLTRB(12, 14, 12, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Row(
            children: [
              Icon(Icons.schedule_rounded, size: 16, color: forest),
              SizedBox(width: 8),
              Text(
                '当天记录节奏',
                style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
              ),
            ],
          ),
          const SizedBox(height: 4),
          const Text(
            '按小时汇总这一天的记录（你的时区）',
            style: TextStyle(fontSize: 11, color: muted),
          ),
          const SizedBox(height: 12),
          ReviewStackedBars(
            days: points,
            labels: [for (final point in points) point.date.substring(0, 2)],
          ),
          const SizedBox(height: 6),
          const ReviewLegend([
            (color: reviewHealthColor, label: '健康'),
            (color: reviewPlanColor, label: '计划'),
            (color: reviewOtherColor, label: '其他'),
          ]),
        ],
      ),
    ),
  );
}

/// 日报专用：当天健康记录的类型构成（按次数，不混时长与热量）。
Widget _dayHealthDonut(HealthDigest health) => Surface(
  child: Padding(
    padding: const EdgeInsets.fromLTRB(12, 14, 12, 12),
    child: Column(
      children: [
        const Row(
          children: [
            Icon(Icons.pie_chart_outline_rounded, size: 16, color: forest),
            SizedBox(width: 8),
            Text(
              '今日健康记录',
              style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
            ),
          ],
        ),
        const SizedBox(height: 4),
        const Text(
          '按记录次数构成，不代表时长或热量大小',
          style: TextStyle(fontSize: 11, color: muted),
        ),
        ReviewDonut(
          slices: [
            (value: health.exercises, color: forest, label: '运动'),
            (value: health.meals, color: reviewOtherColor, label: '饮食'),
            (value: health.checkins, color: reviewSleepColor, label: '打卡'),
          ],
        ),
      ],
    ),
  ),
);

/// 日/周回顾里的健康摘要：饮食（含估算热量）、运动（时长）、打卡（睡眠与评分）。
Widget _healthCard(HealthDigest health, {required bool weekly}) {
  final period = weekly ? '这一周' : '这一天';
  if (health.meals == 0 &&
      health.exercises == 0 &&
      health.checkins == 0 &&
      health.device_sources.isEmpty) {
    return Surface(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        child: Text(
          '$period还没有健康记录。在健康页记录饮食、运动或身心打卡后，会汇总在这里。',
          style: const TextStyle(fontSize: 13, color: muted, height: 1.6),
        ),
      ),
    );
  }
  final ratings = <String>[
    if (health.stress_rating != null)
      '平均压力 ${health.stress_rating!.toStringAsFixed(1)}/5',
    if (health.energy_rating != null)
      '平均精力 ${health.energy_rating!.toStringAsFixed(1)}/5',
  ];
  return Surface(
    child: Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 14),
      child: Column(
        children: [
          Row(
            children: [
              _highlightCell(
                Icons.directions_run_outlined,
                '${health.exercise_minutes} 分钟',
                health.exercises > 0 ? '运动 · ${health.exercises} 次' : '运动',
              ),
              _highlightCell(
                Icons.restaurant_menu_outlined,
                '${health.meals} 顿',
                health.energy_kcal > 0
                    ? '饮食 · 约 ${health.energy_kcal} 千卡'
                    : '饮食',
              ),
            ],
          ),
          const SizedBox(height: 14),
          Row(
            children: [
              _highlightCell(
                Icons.self_improvement_outlined,
                '${health.checkins} 次',
                '身心打卡',
              ),
              _highlightCell(
                Icons.bedtime_outlined,
                health.sleep_hours == null ? '—' : '${health.sleep_hours} 小时',
                '自报平均睡眠',
              ),
            ],
          ),
          if (ratings.isNotEmpty) ...[
            const SizedBox(height: 10),
            Text(
              ratings.join(' · '),
              style: const TextStyle(fontSize: 12, color: sage),
            ),
          ],
          for (final source in health.device_sources)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 18, 12, 0),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Divider(),
                  Text(
                    source.provider == 'oppo_demo'
                        ? 'OPPO 模拟设备'
                        : source.provider,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    '${source.days} 天 · ${source.steps} 步 · 设备运动 ${source.exercise_minutes} 分钟',
                  ),
                  if (source.sleep_hours != null)
                    Text('设备平均睡眠 ${source.sleep_hours} 小时'),
                ],
              ),
            ),
        ],
      ),
    ),
  );
}

/// 周回顾内容：总结、统计、亮点、逐日分布与最近记录。
List<Widget> _weekContent(WeekOverview week) {
  return [
    Surface(
      color: mint,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '✦ WEEKLY REFLECTION · '
            '${week.week_start.substring(5)} - ${week.week_end.substring(5)}',
            style: const TextStyle(fontSize: 11, color: sage),
          ),
          const SizedBox(height: 10),
          Text(week.summary, style: const TextStyle(height: 1.8)),
          const SizedBox(height: 8),
          const Text(
            '根据已保存的记录整理，不推断未记录的生活。',
            style: TextStyle(fontSize: 12, color: sage),
          ),
        ],
      ),
    ),
    const SizedBox(height: 14),
    const Text('本周记录', style: TextStyle(fontWeight: FontWeight.bold)),
    const SizedBox(height: 8),
    Surface(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 14),
        child: Row(
          children: [
            _statCell('全部', week.total),
            _statDivider(),
            _statCell('健康', week.health),
            _statDivider(),
            _statCell('计划', week.planning),
            _statDivider(),
            _statCell('完成事件', week.completed),
          ],
        ),
      ),
    ),
    const SizedBox(height: 14),
    Surface(
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 14),
        child: Column(
          children: [
            Row(
              children: [
                _highlightCell(
                  Icons.check_circle_outline,
                  '${week.tasks_completed}',
                  '完成待办',
                ),
                _highlightCell(
                  Icons.timer_outlined,
                  '${week.focus_minutes}',
                  '专注分钟',
                ),
              ],
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                _highlightCell(
                  Icons.event_available_outlined,
                  '${week.active_days}/7',
                  '有记录天数',
                ),
                _highlightCell(
                  Icons.local_fire_department_outlined,
                  week.top_day.isEmpty ? '—' : week.top_day,
                  '最活跃的一天',
                  small: true,
                ),
              ],
            ),
          ],
        ),
      ),
    ),
    const SizedBox(height: 18),
    const Text('本周健康', style: TextStyle(fontWeight: FontWeight.bold)),
    const SizedBox(height: 8),
    _healthCard(week.health_digest, weekly: true),
    const SizedBox(height: 18),
    _rhythmChart(week.days),
    const SizedBox(height: 14),
    _healthTrendChart(week.days),
    const SizedBox(height: 14),
    _compositionCard(week),
    const SizedBox(height: 18),
    const Text('最近记录', style: TextStyle(fontWeight: FontWeight.bold)),
    const SizedBox(height: 12),
    if (week.timeline.isEmpty)
      const EmptyState(
        icon: Icons.auto_stories_outlined,
        title: '这一周，等待你的记录',
        message: '在健康或计划中记录后，会在这里按天串起来。',
      )
    else
      _Timeline(
        events: week.timeline.take(8).toList(),
        timezone: week.timezone,
      ),
  ];
}

/// 亮点卡里的单个指标：图标 + 数值 + 标签。
Widget _highlightCell(
  IconData icon,
  String value,
  String label, {
  bool small = false,
}) => Expanded(
  child: Row(
    children: [
      Icon(icon, size: 20, color: forest),
      const SizedBox(width: 8),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: small ? 13 : 18,
                fontWeight: FontWeight.w700,
                color: forest,
              ),
            ),
            Text(label, style: const TextStyle(fontSize: 11, color: muted)),
          ],
        ),
      ),
    ],
  ),
);

/// 竖向时间轴：左侧时刻，中间圆点连线，右侧按模块区分的图标与内容。
class _Timeline extends StatelessWidget {
  const _Timeline({required this.events, required this.timezone});
  final List<TimelineEvent> events;
  final String timezone;

  static const _amber = Color(0xffe0a45c);

  (IconData, String) _visual(String eventType) => switch (eventType) {
    'health.meal.recorded.v1' => (Icons.restaurant_menu, '饮食'),
    'health.exercise.recorded.v1' => (Icons.fitness_center, '运动'),
    'health.checkin.recorded.v1' => (Icons.self_improvement, '身心打卡'),
    'planning.task.created.v1' => (Icons.add_task, '新建待办'),
    'planning.task.completed.v1' => (Icons.check_circle, '完成待办'),
    'planning.task.reopened.v1' => (Icons.undo, '重开待办'),
    'planning.focus.completed.v1' => (Icons.timer, '专注'),
    _ => (Icons.notes, '记录'),
  };

  Color _statusColor(String status) => switch (status) {
    'completed' => forest,
    'planned' => _amber,
    _ => sage,
  };

  @override
  Widget build(BuildContext context) {
    final children = <Widget>[];
    for (var i = 0; i < events.length; i++) {
      final event = events[i];
      final (icon, label) = _visual(event.event_type);
      final color = _statusColor(event.status);
      final statusLabel = {
        'planned': '计划中',
        'completed': '已完成',
        'recorded': '已记录',
        'estimated': '估算',
      }[event.status];
      children.add(
        IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SizedBox(
                width: 52,
                child: Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: Text(
                    clockLabel(event.occurred_at, timezone),
                    textAlign: TextAlign.right,
                    style: const TextStyle(fontSize: 12, color: sage),
                  ),
                ),
              ),
              SizedBox(
                width: 30,
                child: Column(
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 10),
                      child: Container(
                        width: 12,
                        height: 12,
                        decoration: BoxDecoration(
                          color: mint,
                          shape: BoxShape.circle,
                          border: Border.all(color: color, width: 1.5),
                        ),
                        child: Icon(icon, size: 7, color: color),
                      ),
                    ),
                    Expanded(
                      child: Container(
                        width: 1.5,
                        color: i == events.length - 1
                            ? Colors.transparent
                            : sage.withValues(alpha: 0.25),
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.only(left: 8, bottom: 10),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        event.title,
                        style: const TextStyle(
                          fontWeight: FontWeight.w600,
                          height: 1.4,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '$label · $statusLabel',
                        style: const TextStyle(fontSize: 12, color: sage),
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
    return Column(children: children);
  }
}

class _Settings extends StatefulWidget {
  const _Settings({
    required this.user,
    required this.api,
    required this.onUpdate,
    required this.onLogout,
    required this.onDataChanged,
    this.onDesktopDiscussion,
  });
  final Profile user;
  final IdentityApi api;
  final ValueChanged<Profile> onUpdate;
  final Future<void> Function() onLogout;
  final VoidCallback onDataChanged;
  final ValueChanged<String>? onDesktopDiscussion;
  @override
  State<_Settings> createState() => _SettingsState();
}

class _SettingsState extends State<_Settings> {
  late final _name = TextEditingController(text: widget.user.display_name);
  late final _timezone = TextEditingController(text: widget.user.timezone);
  late final Map<String, bool> _prefs = widget.user.preferences.toJson().map(
    (k, v) => MapEntry(k, v as bool),
  );
  bool _busy = false;
  String? _error;
  @override
  void dispose() {
    _name.dispose();
    _timezone.dispose();
    super.dispose();
  }

  Future<void> _save(bool profile) async {
    if (_busy) return;
    if (profile && _name.text.trim().isEmpty) {
      setState(() => _error = '请输入昵称');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final updated = profile
          ? await widget.api.update(_name.text.trim(), _timezone.text.trim())
          : await widget.api.preferences(_prefs);
      if (mounted) {
        widget.onUpdate(updated);
        notify(context, profile ? '个人资料已保存' : '偏好与授权已保存');
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _logout() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('退出登录？'),
        content: const Text('已保存的生活记录会保留。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('确认退出'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await widget.onLogout();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Surface(
        child: Column(
          children: [
            TextField(
              controller: _name,
              maxLength: 100,
              decoration: const InputDecoration(labelText: '昵称'),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: _timezone,
              decoration: const InputDecoration(
                labelText: '时区',
                hintText: 'Asia/Shanghai',
              ),
            ),
            const SizedBox(height: 12),
            OutlinedButton(
              onPressed: _busy ? null : () => _save(true),
              child: const Text('保存资料'),
            ),
          ],
        ),
      ),
      const SizedBox(height: 14),
      Surface(
        child: Column(
          children: [
            ...const {
              'proactive': ('主动建议', '保存主动建议偏好，执行前需你确认'),
              'proactive_questions': ('每日三问', '按你自己留下记录的时间点，一天主动问三句'),
              'health_nudge': ('健康关怀', '健康提醒尚未接通'),
              'carbon_nudge': ('低碳建议', '低碳提醒尚未接通'),
              'health_visible': ('健康数据展示', '关闭不删除历史记录'),
              'carbon_visible': ('碳足迹展示', '保存展示偏好'),
              'daily_summary': ('自动日记', '每天早晨整理昨日记录，也可手动更新'),
              'weekly_summary': ('自动周记', '新一周整理上一自然周的记录'),
              'agent_health_access': ('允许 Agent 读取健康数据', '开启后才能在对话中汇总'),
              'agent_planning_access': ('允许 Agent 读取计划数据', '开启后才能在对话中汇总'),
              'agent_delegation_suggest': ('委派建议', '有合适的待办时，建议派给桌面 Agent 执行'),
            }.entries.map(
              (e) => SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(e.value.$1, style: const TextStyle(fontSize: 14)),
                subtitle: Text(
                  e.value.$2,
                  style: const TextStyle(fontSize: 12),
                ),
                value: _prefs[e.key]!,
                onChanged: _busy
                    ? null
                    : (value) => setState(() => _prefs[e.key] = value),
              ),
            ),
            FilledButton(
              onPressed: _busy ? null : () => _save(false),
              child: const Text('保存偏好与授权'),
            ),
          ],
        ),
      ),
      const SizedBox(height: 14),
      PersonalizationSettings(
        api: widget.api.client,
        onChanged: widget.onDataChanged,
      ),
      const SizedBox(height: 14),
      Semantics(
        container: true,
        child: Surface(
          onTap: () async {
            await Navigator.push<void>(
              context,
              MaterialPageRoute(
                builder: (_) => ConnectionsPage(api: widget.api.client),
              ),
            );
            if (mounted) widget.onDataChanged();
          },
          child: const ListTile(
            contentPadding: EdgeInsets.zero,
            leading: Icon(Icons.watch_outlined),
            title: Text('数据连接', style: TextStyle(fontSize: 14)),
            subtitle: Text('OPPO 模拟设备与导入记录', style: TextStyle(fontSize: 12)),
            trailing: Icon(Icons.chevron_right),
          ),
        ),
      ),
      const SizedBox(height: 14),
      Surface(
        onTap: () async {
          await Navigator.push<void>(
            context,
            MaterialPageRoute(
              builder: (_) => LifeCapturePage(
                api: widget.api.client,
                userId: widget.user.id,
              ),
            ),
          );
          if (mounted) widget.onDataChanged();
        },
        child: const ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(Icons.mic_none),
          title: Text('录音设置', style: TextStyle(fontSize: 14)),
          subtitle: Text('手表录音、心率变化与本地片段', style: TextStyle(fontSize: 12)),
          trailing: Icon(Icons.chevron_right),
        ),
      ),
      const SizedBox(height: 14),
      _DesktopEntry(
        client: widget.api.client,
        timezone: widget.user.timezone,
        onDiscuss: widget.onDesktopDiscussion,
      ),
      Surface(
        onTap: () => openAboutPage(context, widget.api.client),
        child: Row(
          children: [
            const CircleAvatar(
              radius: 20,
              child: Icon(Icons.info_outline, size: 20),
            ),
            const SizedBox(width: 12),
            const Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '关于交我衡',
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
                  ),
                  Text(
                    '功能介绍 · 更新日志 · 检查更新',
                    style: TextStyle(fontSize: 12, color: muted),
                  ),
                ],
              ),
            ),
            const Icon(Icons.chevron_right, size: 20, color: muted),
          ],
        ),
      ),
      const AndroidDownload(),
      if (_error != null) ErrorNotice(_error!),
      const SizedBox(height: 16),
      OutlinedButton.icon(
        onPressed: _busy ? null : _logout,
        icon: const Icon(Icons.logout),
        label: const Text('退出登录'),
      ),
    ],
  );
}

/// 「我的」里的信风入口。状态只报云端真实数字，取不到就如实说取不到。
class _DesktopEntry extends StatefulWidget {
  const _DesktopEntry({
    required this.client,
    required this.timezone,
    this.onDiscuss,
  });
  final ValueChanged<String>? onDiscuss;
  final ApiClient client;
  final String timezone;
  @override
  State<_DesktopEntry> createState() => _DesktopEntryState();
}

class _DesktopEntryState extends State<_DesktopEntry> {
  late Future<BridgeStatus> _future;
  Timer? _poller;

  @override
  void initState() {
    super.initState();
    _future = _readStatus();
  }

  Future<BridgeStatus> _readStatus() =>
      DesktopApi(widget.client).status().whenComplete(() {
        _poller?.cancel();
        if (mounted) {
          _poller = Timer(const Duration(seconds: 12), _reloadStatus);
        }
      });

  void _reloadStatus() {
    _poller?.cancel();
    if (mounted) {
      setState(() {
        _future = _readStatus();
      });
    }
  }

  @override
  void dispose() {
    _poller?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<BridgeStatus>(
    future: _future,
    builder: (context, snapshot) {
      final status = snapshot.data;
      final subtitle = switch (snapshot.connectionState) {
        ConnectionState.waiting when status == null => '正在读取桌面状态',
        _ when status == null => '没读到设备状态，打开后可重试',
        _ when status.devices == 0 => '还没有配对的电脑，在电脑上登录「交我衡」后出现',
        _ =>
          '${status.online_devices}/${status.devices} 台电脑在线 · '
              '${status.active_tasks} 个任务进行中',
      };
      return Surface(
        onTap: () async {
          final discussion = await openDesktopPage(
            context,
            widget.client,
            timezone: widget.timezone,
          );
          if (mounted && discussion != null) widget.onDiscuss?.call(discussion);
          _reloadStatus();
        },
        child: Row(
          children: [
            const CircleAvatar(
              radius: 20,
              child: Icon(Icons.computer, size: 20),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    '桌面 Agent',
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
                  ),
                  Text(
                    subtitle,
                    style: const TextStyle(fontSize: 12, color: muted),
                  ),
                ],
              ),
            ),
            const Icon(Icons.chevron_right, size: 20, color: muted),
          ],
        ),
      );
    },
  );
}
