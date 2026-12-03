import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';

const _accentOrange = Color(0xfff09a5a);

class _SectionTitle extends StatelessWidget {
  const _SectionTitle(this.title, this.hint);
  final String title;
  final String hint;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 4),
        Text(hint, style: const TextStyle(fontSize: 12, color: sage)),
      ],
    ),
  );
}

class _RatingField extends StatelessWidget {
  const _RatingField({
    required this.label,
    required this.value,
    required this.onChanged,
  });
  final String label;
  final int? value;
  final ValueChanged<int?> onChanged;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      FieldLabel(label),
      DropdownButtonFormField<String>(
        initialValue: value?.toString(),
        isExpanded: true,
        icon: const Icon(Icons.expand_more, size: 20, color: sage),
        dropdownColor: Colors.white,
        borderRadius: BorderRadius.circular(12),
        style: const TextStyle(fontSize: 14, color: ink),
        decoration: const InputDecoration(),
        items: [
          DropdownMenuItem(
            value: null,
            child: Text('未记录', style: TextStyle(color: sage)),
          ),
          for (final v in [1, 2, 3, 4, 5])
            DropdownMenuItem(value: '$v', child: Text('$v / 5')),
        ],
        onChanged: (v) => onChanged(v == null ? null : int.parse(v)),
      ),
    ],
  );
}

/// 时间线上的一条记录，三类来源合并后统一按时间排序。
class _TimelineEntry {
  const _TimelineEntry({
    required this.at,
    required this.icon,
    required this.title,
    required this.meta,
    required this.source,
  });
  final DateTime at;
  final IconData icon;
  final String title;
  final String meta;
  final String source;
}

class HealthPage extends StatefulWidget {
  const HealthPage({
    required this.api,
    required this.visible,
    required this.navigate,
    this.active = true,
    super.key,
  });
  final ApiClient api;
  final bool active;
  final bool visible;
  final ValueChanged<int> navigate;
  @override
  State<HealthPage> createState() => _HealthPageState();
}

class _HealthPageState extends State<HealthPage> {
  final _mealItems = TextEditingController();
  final _mealMin = TextEditingController();
  final _mealMax = TextEditingController();
  final _activity = TextEditingController();
  final _duration = TextEditingController();
  final _sleep = TextEditingController();
  int? _stress, _energy;
  String? _activityKind;
  static const _activityOther = '其他…';
  static const _activityPresets = [
    '步行',
    '跑步',
    '骑行',
    '游泳',
    '力量训练',
    '瑜伽',
    '球类运动',
    '跳绳',
    '登山徒步',
    _activityOther,
  ];

  List<Meal> _meals = [];
  List<Exercise> _exercises = [];
  List<Checkin> _checkins = [];
  bool _loading = true, _saving = false;
  int _generation = 0;
  String? _error;

  // 日历：周/月视图 + 有记录打点 + 选日过滤。
  bool _calendarVisible = true;
  String _calendarMode = 'week';
  DateTime _month = DateTime(DateTime.now().year, DateTime.now().month);
  DateTime _monday = _mondayOf(DateTime.now());
  DateTime? _selectedDay;
  Map<String, DailyActivity> _daily = {};

  // 最近记录的展示上限；更早的记录通过日历按天查看。
  static const _pageSize = 12;
  int _visibleCount = _pageSize;

  // 拍照识图。
  bool _analyzing = false;
  MealImageSuggestion? _suggestion;

  static DateTime _mondayOf(DateTime day) => DateTime(
    day.year,
    day.month,
    day.day,
  ).subtract(Duration(days: day.weekday - 1));

  static DateTime _dayKey(DateTime day) =>
      DateTime(day.year, day.month, day.day);

  static String _isoDay(DateTime day) =>
      '${day.year.toString().padLeft(4, '0')}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(HealthPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.active && widget.active) _load();
  }

  @override
  void dispose() {
    for (final c in [
      _mealItems,
      _mealMin,
      _mealMax,
      _activity,
      _duration,
      _sleep,
    ]) {
      c.dispose();
    }
    super.dispose();
  }

  /// 日历当前可见范围（含选中的日期），用于按日统计打点。
  (DateTime, DateTime) get _calendarRange {
    DateTime first, last;
    if (_calendarMode == 'week') {
      first = _monday;
      last = _monday.add(const Duration(days: 6));
    } else {
      first = DateTime(_month.year, _month.month);
      last = DateTime(_month.year, _month.month + 1, 0);
    }
    final selected = _selectedDay;
    if (selected != null) {
      if (selected.isBefore(first)) first = _dayKey(selected);
      if (selected.isAfter(last)) last = _dayKey(selected);
    }
    return (first, last);
  }

  Future<void> _load() async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
    });
    final day = _selectedDay == null ? null : _isoDay(_selectedDay!);
    final dayQuery = day == null ? '' : '&day=$day';
    final limit = day == null ? 20 : 100;
    final (first, last) = _calendarRange;
    try {
      final results = await Future.wait([
        widget.api.list('/health/meals?limit=$limit$dayQuery'),
        widget.api.list('/health/exercises?limit=$limit$dayQuery'),
        widget.api.list('/health/checkins?limit=$limit$dayQuery'),
        widget.api.list(
          '/health/daily?date_from=${_isoDay(first)}&date_to=${_isoDay(last)}',
        ),
      ]);
      if (mounted && generation == _generation) {
        setState(() {
          _meals = results[0]
              .map((v) => Meal.fromJson(v as Map<String, dynamic>))
              .toList();
          _exercises = results[1]
              .map((v) => Exercise.fromJson(v as Map<String, dynamic>))
              .toList();
          _checkins = results[2]
              .map((v) => Checkin.fromJson(v as Map<String, dynamic>))
              .toList();
          _daily = {
            for (final v in results[3])
              (v as Map<String, dynamic>)['date'] as String:
                  DailyActivity.fromJson(v),
          };
        });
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

  void _selectDay(DateTime day) {
    setState(() {
      _selectedDay =
          _selectedDay != null && _dayKey(_selectedDay!) == _dayKey(day)
          ? null
          : _dayKey(day);
      _visibleCount = _pageSize;
    });
    _load();
  }

  Future<void> _save(Future<void> Function() action, String success) async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await action();
      if (!mounted) return;
      notify(context, success);
      FocusScope.of(context).unfocus();
      await _load();
    } catch (e) {
      if (mounted) {
        _invalid(e.toString());
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  void _invalid(String message) {
    setState(() => _error = message);
    notify(context, message);
  }

  double? _number(String text, {bool integer = false}) {
    final value = double.tryParse(text.trim());
    if (value == null) return null;
    return integer ? value.roundToDouble() : value;
  }

  Future<void> _saveMeal() async {
    final items = _mealItems.text
        .split(RegExp('[,，、;；\\n]'))
        .map((v) => v.trim())
        .where((v) => v.isNotEmpty)
        .toList();
    if (items.isEmpty) {
      _invalid('请填写吃了什么，用顿号或逗号分隔。');
      return;
    }
    final min = _number(_mealMin.text);
    final max = _number(_mealMax.text);
    if ((min == null) != (max == null)) {
      _invalid('能量区间请同时填写两个值，或都留空。');
      return;
    }
    if (min != null && max! < min) {
      _invalid('能量上限不能小于下限。');
      return;
    }
    await _save(() async {
      final body = <String, dynamic>{'items': items};
      if (min != null) {
        body['energy_min_kcal'] = min;
        body['energy_max_kcal'] = max;
      }
      await widget.api.object('/health/meals', method: 'POST', body: body);
      _mealItems.clear();
      _mealMin.clear();
      _mealMax.clear();
    }, '饮食已记录，也已加入时间线');
  }

  Future<void> _saveExercise() async {
    final preset = _activityKind;
    final activity = preset == null || preset == _activityOther
        ? _activity.text.trim()
        : preset;
    final minutes = _number(_duration.text, integer: true);
    if (activity.isEmpty) {
      _invalid('请选择运动类型；选「其他…」时需自行填写内容。');
      return;
    }
    if (minutes == null || minutes < 1 || minutes > 1440) {
      _invalid('运动时长请填写 1-1440 分钟的整数。');
      return;
    }
    await _save(() async {
      await widget.api.object(
        '/health/exercises',
        method: 'POST',
        body: {'activity': activity, 'duration_minutes': minutes.round()},
      );
      _activity.clear();
      _duration.clear();
      setState(() => _activityKind = null);
    }, '运动已记录，也已加入时间线');
  }

  Future<void> _saveCheckin() async {
    final sleep = _number(_sleep.text);
    if (_sleep.text.trim().isNotEmpty &&
        (sleep == null || sleep < 0 || sleep > 24)) {
      _invalid('睡眠时长请填写 0-24 小时。');
      return;
    }
    if (sleep == null && _stress == null && _energy == null) {
      _invalid('睡眠、压力、精力至少记录一项。');
      return;
    }
    await _save(() async {
      final body = <String, dynamic>{};
      if (sleep != null) body['sleep_hours'] = sleep;
      if (_stress != null) body['stress_rating'] = _stress;
      if (_energy != null) body['energy_rating'] = _energy;
      await widget.api.object('/health/checkins', method: 'POST', body: body);
      _sleep.clear();
      setState(() {
        _stress = null;
        _energy = null;
      });
    }, '身心打卡已记录，也已加入时间线');
  }

  // ---- 拍照识别 ----

  Future<void> _pickAndAnalyze() async {
    if (_analyzing) return;
    final picker = ImagePicker();
    final picked = await picker.pickImage(
      source: ImageSource.gallery,
      maxWidth: 1600,
      maxHeight: 1600,
      imageQuality: 72,
    );
    if (picked == null || !mounted) return;
    setState(() {
      _analyzing = true;
      _suggestion = null;
      _error = null;
    });
    try {
      final bytes = await picked.readAsBytes();
      final name = picked.name.toLowerCase();
      final mime = name.endsWith('.png')
          ? 'image/png'
          : name.endsWith('.webp')
          ? 'image/webp'
          : 'image/jpeg';
      final result = await widget.api.object(
        '/health/meals/analyze-image',
        method: 'POST',
        body: {'mime_type': mime, 'data_base64': base64Encode(bytes)},
        timeout: const Duration(seconds: 90),
      );
      if (!mounted) return;
      setState(() => _suggestion = MealImageSuggestion.fromJson(result));
      if (_suggestion?.status == 'ok') {
        notify(context, '识别完成，请核对结果后再确认。');
      }
    } catch (e) {
      if (mounted) _invalid(e.toString());
    } finally {
      if (mounted) setState(() => _analyzing = false);
    }
  }

  Future<void> _confirmSuggestion() async {
    final suggestion = _suggestion;
    if (suggestion == null) return;
    await _save(() async {
      final body = <String, dynamic>{
        'image_id': suggestion.image_id,
        'items': suggestion.items,
        if (suggestion.energy_min_kcal != null)
          'energy_min_kcal': suggestion.energy_min_kcal,
        if (suggestion.energy_max_kcal != null)
          'energy_max_kcal': suggestion.energy_max_kcal,
        if (suggestion.model_version != null)
          'model_version': suggestion.model_version,
      };
      await widget.api.object(
        '/health/meals/confirm-image',
        method: 'POST',
        body: body,
      );
      setState(() => _suggestion = null);
    }, '这餐已按 AI 识别结果记录，可随时在记录里核对');
  }

  // ---- 时间线合并 ----

  List<_TimelineEntry> get _entries {
    final entries = <_TimelineEntry>[
      for (final m in _meals)
        _TimelineEntry(
          at: DateTime.tryParse(m.occurred_at)?.toLocal() ?? DateTime.now(),
          icon: Icons.restaurant_outlined,
          title: m.items.join('、'),
          meta:
              '${_clock(m.occurred_at)}'
              '${m.energy_min_kcal != null ? ' · ${m.energy_min_kcal!.round()}-${m.energy_max_kcal!.round()} kcal' : ''}',
          source: m.source,
        ),
      for (final e in _exercises)
        _TimelineEntry(
          at: DateTime.tryParse(e.occurred_at)?.toLocal() ?? DateTime.now(),
          icon: Icons.directions_run_outlined,
          title: e.activity,
          meta: '${_clock(e.occurred_at)} · ${e.duration_minutes} 分钟',
          source: e.source,
        ),
      for (final c in _checkins)
        _TimelineEntry(
          at: DateTime.tryParse(c.occurred_at)?.toLocal() ?? DateTime.now(),
          icon: Icons.self_improvement_outlined,
          title: [
            if (c.sleep_hours != null)
              '睡眠 ${c.sleep_hours! % 1 == 0 ? c.sleep_hours!.round() : c.sleep_hours} 小时',
            if (c.stress_rating != null) '压力 ${c.stress_rating}/5',
            if (c.mood_note != null) '心情：${c.mood_note}',
            if (c.energy_rating != null) '精力 ${c.energy_rating}/5',
          ].join(' · '),
          meta: _clock(c.occurred_at),
          source: c.source,
        ),
    ]..sort((a, b) => b.at.compareTo(a.at));
    return entries;
  }

  String _clock(String iso) {
    final parsed = DateTime.tryParse(iso)?.toLocal();
    if (parsed == null) return '';
    return '${parsed.hour.toString().padLeft(2, '0')}:${parsed.minute.toString().padLeft(2, '0')}';
  }

  String _dayLabel(DateTime day) {
    final diff = _dayKey(DateTime.now()).difference(_dayKey(day)).inDays;
    if (diff == 0) return '今天';
    if (diff == 1) return '昨天';
    return '${day.month}月${day.day}日';
  }

  bool _isToday(String iso) {
    final parsed = DateTime.tryParse(iso)?.toLocal();
    return parsed != null && _dayKey(parsed) == _dayKey(DateTime.now());
  }

  Widget _metric(
    String icon,
    String label,
    String value,
    String sub, {
    bool soft = false,
  }) => Expanded(
    child: Surface(
      color: soft ? mint : Colors.white,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '$icon $label',
            style: const TextStyle(fontSize: 12, color: sage),
          ),
          const SizedBox(height: 8),
          Text(
            value,
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 4),
          Text(sub, style: const TextStyle(fontSize: 12, color: muted)),
        ],
      ),
    ),
  );

  // ---- 日历卡片 ----

  Widget _calendarCard() {
    final isWeek = _calendarMode == 'week';
    return Surface(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  isWeek
                      ? '${_monday.month}月${_monday.day}日 - ${_monday.add(const Duration(days: 6)).month}月${_monday.add(const Duration(days: 6)).day}日'
                      : '${_month.year}年${_month.month}月',
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
              IconButton(
                tooltip: '收起日历',
                iconSize: 20,
                visualDensity: VisualDensity.compact,
                onPressed: () => setState(() => _calendarVisible = false),
                icon: const Icon(Icons.keyboard_arrow_up, color: sage),
              ),
            ],
          ),
          Row(
            children: [
              SegmentedButton<String>(
                segments: const [
                  ButtonSegment(value: 'week', label: Text('周')),
                  ButtonSegment(value: 'month', label: Text('月')),
                ],
                selected: {_calendarMode},
                showSelectedIcon: false,
                style: const ButtonStyle(visualDensity: VisualDensity.compact),
                onSelectionChanged: (selection) => setState(() {
                  _calendarMode = selection.first;
                  _selectedDay = null;
                }),
              ),
              const Spacer(),
              IconButton(
                tooltip: isWeek ? '上一周' : '上个月',
                visualDensity: VisualDensity.compact,
                onPressed: () => setState(() {
                  if (isWeek) {
                    _monday = _monday.subtract(const Duration(days: 7));
                  } else {
                    _month = DateTime(_month.year, _month.month - 1);
                  }
                  _selectedDay = null;
                }),
                icon: const Icon(Icons.chevron_left, color: sage),
              ),
              IconButton(
                tooltip: isWeek ? '下一周' : '下个月',
                visualDensity: VisualDensity.compact,
                onPressed: () => setState(() {
                  if (isWeek) {
                    _monday = _monday.add(const Duration(days: 7));
                  } else {
                    _month = DateTime(_month.year, _month.month + 1);
                  }
                  _selectedDay = null;
                }),
                icon: const Icon(Icons.chevron_right, color: sage),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Row(
            children: [
              for (final label in const ['一', '二', '三', '四', '五', '六', '日'])
                Expanded(
                  child: Center(
                    child: Text(
                      label,
                      style: const TextStyle(fontSize: 11, color: sage),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 4),
          if (isWeek) _weekRow() else _monthGrid(),
          if (_selectedDay != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      '已选 ${_dayLabel(_selectedDay!)}，下面只看这一天的记录。',
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                  TextButton(
                    onPressed: () => _selectDay(_selectedDay!),
                    child: const Text('清除选择'),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 4),
          Row(
            children: [
              _legendDot(forest, '饮食'),
              const SizedBox(width: 10),
              _legendDot(_accentOrange, '运动'),
              const SizedBox(width: 10),
              _legendDot(sage, '打卡'),
            ],
          ),
        ],
      ),
    );
  }

  Widget _legendDot(Color color, String label) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Container(
        width: 6,
        height: 6,
        decoration: BoxDecoration(color: color, shape: BoxShape.circle),
      ),
      const SizedBox(width: 4),
      Text(label, style: const TextStyle(fontSize: 11, color: muted)),
    ],
  );

  Widget _dayCell(DateTime day, {bool faded = false}) {
    final counts = _daily[_isoDay(day)];
    final mealCount = counts?.meals ?? 0;
    final exerciseCount = counts?.exercises ?? 0;
    final checkinCount = counts?.checkins ?? 0;
    final isSelected =
        _selectedDay != null && _dayKey(_selectedDay!) == _dayKey(day);
    final isToday = _dayKey(day) == _dayKey(DateTime.now());
    return Expanded(
      child: InkWell(
        borderRadius: BorderRadius.circular(10),
        onTap: () => _selectDay(day),
        child: Container(
          margin: const EdgeInsets.all(1),
          padding: const EdgeInsets.symmetric(vertical: 6),
          decoration: BoxDecoration(
            color: isSelected ? mint : Colors.transparent,
            borderRadius: BorderRadius.circular(10),
            border: isToday && !isSelected
                ? Border.all(color: forest.withValues(alpha: .5))
                : null,
          ),
          child: Column(
            children: [
              Text(
                '${day.day}',
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: isToday || isSelected
                      ? FontWeight.w700
                      : FontWeight.w400,
                  color: faded ? sage : (isSelected ? forest : ink),
                ),
              ),
              const SizedBox(height: 4),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  if (mealCount > 0) _cellDot(forest),
                  if (exerciseCount > 0) _cellDot(_accentOrange),
                  if (checkinCount > 0) _cellDot(sage),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _cellDot(Color color) => Container(
    width: 5,
    height: 5,
    margin: const EdgeInsets.symmetric(horizontal: 1),
    decoration: BoxDecoration(color: color, shape: BoxShape.circle),
  );

  Widget _weekRow() {
    final days = List.generate(7, (i) => _monday.add(Duration(days: i)));
    return Row(children: [for (final day in days) _dayCell(day)]);
  }

  Widget _monthGrid() {
    final first = DateTime(_month.year, _month.month);
    final leading = first.weekday - 1;
    final daysInMonth = DateTime(_month.year, _month.month + 1, 0).day;
    final rows = ((leading + daysInMonth) / 7).ceil();
    return Column(
      children: [
        for (var r = 0; r < rows; r++)
          Row(
            children: [
              for (var c = 0; c < 7; c++)
                Builder(
                  builder: (context) {
                    final dayNumber = r * 7 + c - leading + 1;
                    if (dayNumber < 1 || dayNumber > daysInMonth) {
                      return const Expanded(child: SizedBox(height: 46));
                    }
                    return _dayCell(
                      DateTime(_month.year, _month.month, dayNumber),
                    );
                  },
                ),
            ],
          ),
      ],
    );
  }

  // ---- 记录时间线 ----

  Widget? _sourceChip(String source) {
    switch (source) {
      case 'ai':
        return _pill('AI 识别', mint, forest);
      case 'self_report':
        return _pill('打卡', const Color(0xffeef3ee), muted);
      default:
        return null;
    }
  }

  Widget _pill(String label, Color background, Color foreground) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
    decoration: BoxDecoration(
      color: background,
      borderRadius: BorderRadius.circular(999),
    ),
    child: Text(
      label,
      style: TextStyle(
        fontSize: 10,
        color: foreground,
        fontWeight: FontWeight.w600,
      ),
    ),
  );

  Widget _recordTile(_TimelineEntry entry) => Padding(
    padding: const EdgeInsets.only(top: 10),
    child: Surface(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          CircleAvatar(
            radius: 16,
            backgroundColor: mint,
            child: Icon(entry.icon, size: 16, color: forest),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        entry.title,
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                    ),
                    if (_sourceChip(entry.source) != null)
                      _sourceChip(entry.source)!,
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  entry.meta,
                  style: const TextStyle(
                    fontSize: 12,
                    color: muted,
                    height: 1.6,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );

  /// 根据当前加载到的记录生成一段小结，用对话气泡呈现。
  Widget _summaryBubble() {
    final meals = _meals;
    final exercises = _exercises;
    final checkins = _checkins;
    final scope = _selectedDay == null ? '最近' : _dayLabel(_selectedDay!);
    final kcalMin = meals.fold(0.0, (a, m) => a + (m.energy_min_kcal ?? 0));
    final kcalMax = meals.fold(0.0, (a, m) => a + (m.energy_max_kcal ?? 0));
    final minutes = exercises.fold<int>(0, (a, e) => a + e.duration_minutes);
    final parts = <String>[
      if (meals.isNotEmpty) '${meals.length} 餐饮食',
      if (exercises.isNotEmpty) '$minutes 分钟运动',
      if (checkins.isNotEmpty) '${checkins.length} 次身心打卡',
    ];
    final body = parts.isEmpty
        ? '这一段还没有记录。先从一餐饭或一次运动开始，我会帮你把它们串成时间线。'
        : '你$scope记录了${parts.join('、')}。'
              '${meals.any((m) => m.energy_min_kcal != null) ? '饮食估算合计 ${kcalMin.round()}-${kcalMax.round()} kcal；' : ''}'
              '想聊哪一条，或者补充一段感受，都可以直接说。';
    return Surface(
      color: mint,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const BrandLogo(size: 22),
              const SizedBox(width: 8),
              const Text(
                '交我衡',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: forest,
                ),
              ),
              const SizedBox(width: 6),
              _pill('记录小结', Colors.white, sage),
            ],
          ),
          const SizedBox(height: 8),
          Text(body, style: const TextStyle(height: 1.7, fontSize: 14)),
          const SizedBox(height: 6),
          const Text(
            '根据你已记录的数据自动生成，仅供参考，不构成医疗建议。',
            style: TextStyle(fontSize: 11, color: sage),
          ),
        ],
      ),
    );
  }

  Widget _recordsSection() {
    final entries = _entries;
    final shown = entries.take(_visibleCount).toList();
    final remaining = entries.length - shown.length;
    final tiles = <Widget>[];
    DateTime? lastDay;
    for (final entry in shown) {
      if (lastDay == null || _dayKey(lastDay) != _dayKey(entry.at)) {
        final firstOfDay = lastDay == null;
        tiles.add(
          Padding(
            padding: EdgeInsets.only(top: firstOfDay ? 4 : 14),
            child: Row(
              children: [
                Text(
                  _dayLabel(entry.at),
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: sage,
                  ),
                ),
                const SizedBox(width: 8),
                const Expanded(child: Divider(color: line, thickness: 1)),
              ],
            ),
          ),
        );
        lastDay = entry.at;
      }
      tiles.add(_recordTile(entry));
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeading(
          _selectedDay == null ? '最近记录' : '${_dayLabel(_selectedDay!)}的记录',
        ),
        _summaryBubble(),
        const SizedBox(height: 10),
        if (_loading && entries.isEmpty)
          const Padding(
            padding: EdgeInsets.all(20),
            child: Center(child: CircularProgressIndicator()),
          ),
        if (!_loading && entries.isEmpty && _error == null)
          const EmptyState(
            icon: Icons.spa_outlined,
            title: '从今天的一件小事开始',
            message: '记下一餐或一次运动，生活的变化会慢慢清晰。',
          ),
        ...tiles,
        if (_selectedDay != null &&
            !_loading &&
            entries.isEmpty &&
            _error == null)
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: Text(
              '这一天还没有记录。',
              style: TextStyle(fontSize: 12, color: sage),
            ),
          ),
        if (remaining > 0)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Center(
              child: Column(
                children: [
                  TextButton(
                    onPressed: () => setState(() => _visibleCount += _pageSize),
                    child: Text('加载更多（还有 $remaining 条）'),
                  ),
                  const Text(
                    '为保持页面轻快，这里最多展示最近一段记录；更早的日期在上方日历中选择查看。',
                    style: TextStyle(fontSize: 11, color: sage),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
    onRefresh: _load,
    child: ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: const EdgeInsets.all(20),
      children: [
        const PageTitle('HEALTH & WELLBEING', '关于健康，', '从简单记录开始。'),
        if (!widget.visible)
          const Surface(
            child: Text(
              '健康记录展示已关闭。可在「我的 → 偏好设置」重新开启，历史记录不会因此删除。',
              style: TextStyle(height: 1.8),
            ),
          )
        else ...[
          if (_error != null) ErrorNotice(_error!, retry: _load),
          const _SectionTitle('今日健康概览', '来自你的真实记录，随手更新。'),
          Builder(
            builder: (context) {
              final todayMeals = _meals
                  .where((m) => _isToday(m.occurred_at))
                  .toList();
              final estimated = todayMeals
                  .where((m) => m.energy_min_kcal != null)
                  .toList();
              final minKcal = estimated.fold(
                0.0,
                (a, m) => a + m.energy_min_kcal!,
              );
              final maxKcal = estimated.fold(
                0.0,
                (a, m) => a + m.energy_max_kcal!,
              );
              final minutes = _exercises
                  .where((e) => _isToday(e.occurred_at))
                  .fold<int>(0, (a, e) => a + e.duration_minutes);
              final checkinsToday = _checkins
                  .where((c) => _isToday(c.occurred_at))
                  .toList();
              final latest = checkinsToday.isEmpty ? null : checkinsToday.first;
              final mood = latest?.sleep_hours == null
                  ? '—'
                  : '${latest!.sleep_hours} h';
              final moodDetail = latest == null
                  ? '睡眠 · 压力 · 精力'
                  : [
                      if (latest.stress_rating != null)
                        '压力 ${latest.stress_rating}/5',
                      if (latest.energy_rating != null)
                        '精力 ${latest.energy_rating}/5',
                      '用户自报',
                    ].join(' · ');
              return Column(
                children: [
                  Row(
                    children: [
                      _metric(
                        '🍚',
                        '饮食能量',
                        estimated.isEmpty
                            ? '—'
                            : '${minKcal.round()}–${maxKcal.round()}',
                        'kcal · 已记录估算',
                      ),
                      const SizedBox(width: 10),
                      _metric(
                        '🏃',
                        '运动时长',
                        minutes > 0 ? '$minutes' : '—',
                        '分钟 · 今日运动',
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      _metric('☁', '心理与睡眠', mood, moodDetail, soft: true),
                      const SizedBox(width: 10),
                      _metric('🌱', '生活碳足迹', '—', 'kgCO₂e · 估算未接通', soft: true),
                    ],
                  ),
                ],
              );
            },
          ),
          const SizedBox(height: 14),
          const SectionHeading('记录一下'),
          const SizedBox(height: 14),
          _HealthEntry(
            title: '记一餐',
            subtitle: '用顿号或逗号分隔多种食物；能量区间选填，也可以拍照让 AI 帮你识别。',
            icon: Icons.restaurant_outlined,
            children: [
              FieldLabel('吃了什么'),
              TextField(
                key: const Key('meal-items'),
                controller: _mealItems,
                enabled: !_saving,
                decoration: const InputDecoration(hintText: '例如：米饭、青菜、煎蛋'),
              ),
              const SizedBox(height: 8),
              FieldLabel('能量区间（kcal，选填）'),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _mealMin,
                      enabled: !_saving,
                      keyboardType: TextInputType.number,
                      inputFormatters: [
                        FilteringTextInputFormatter.allow(RegExp(r'[\d.]')),
                      ],
                      decoration: const InputDecoration(hintText: '下限'),
                    ),
                  ),
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 8),
                    child: Text('–', style: TextStyle(color: muted)),
                  ),
                  Expanded(
                    child: TextField(
                      controller: _mealMax,
                      enabled: !_saving,
                      keyboardType: TextInputType.number,
                      inputFormatters: [
                        FilteringTextInputFormatter.allow(RegExp(r'[\d.]')),
                      ],
                      decoration: const InputDecoration(hintText: '上限'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  OutlinedButton.icon(
                    onPressed: _analyzing ? null : _pickAndAnalyze,
                    icon: const Icon(Icons.photo_camera_outlined, size: 18),
                    label: const Text('拍照识别这餐'),
                  ),
                  if (_analyzing) ...[
                    const SizedBox(width: 12),
                    const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                    const SizedBox(width: 6),
                    const Text(
                      'AI 正在识别…',
                      style: TextStyle(fontSize: 12, color: sage),
                    ),
                  ],
                ],
              ),
              if (_suggestion != null) _suggestionCard(_suggestion!),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: _saving ? null : _saveMeal,
                  child: Text(_saving ? '保存中…' : '记录这餐'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          _HealthEntry(
            title: '记一次运动',
            subtitle: '常见运动直接选择，选「其他…」再手动填写。',
            icon: Icons.directions_run_outlined,
            children: [
              FieldLabel('运动类型'),
              DropdownButtonFormField<String>(
                initialValue: _activityKind,
                isExpanded: true,
                icon: const Icon(Icons.expand_more, size: 20, color: sage),
                dropdownColor: Colors.white,
                borderRadius: BorderRadius.circular(12),
                style: const TextStyle(fontSize: 14, color: ink),
                hint: const Text(
                  '选择运动类型',
                  style: TextStyle(fontSize: 14, color: sage),
                ),
                decoration: const InputDecoration(),
                items: [
                  for (final kind in _activityPresets)
                    DropdownMenuItem(value: kind, child: Text(kind)),
                ],
                onChanged: (v) => setState(() => _activityKind = v),
              ),
              if (_activityKind == _activityOther) ...[
                const SizedBox(height: 8),
                TextField(
                  // 独立 PageStorageKey：避免与 ExpansionTile 的展开状态存储冲突
                  // （同 key 链下 Scrollable 会把 bool 误读为滚动偏移 double）。
                  key: const PageStorageKey('activity-other-input'),
                  controller: _activity,
                  enabled: !_saving,
                  decoration: const InputDecoration(hintText: '例如：攀岩、划船'),
                ),
              ],
              const SizedBox(height: 8),
              FieldLabel('时长（分钟）'),
              TextField(
                controller: _duration,
                enabled: !_saving,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: const InputDecoration(hintText: '例如 30'),
              ),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: _saving ? null : _saveExercise,
                  child: Text(_saving ? '保存中…' : '记录运动'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          _HealthEntry(
            title: '身心打卡',
            subtitle: '睡眠时长与当日压力、精力自评，至少记录一项。',
            icon: Icons.self_improvement_outlined,
            children: [
              FieldLabel('睡眠时长（小时，选填）'),
              TextField(
                controller: _sleep,
                enabled: !_saving,
                keyboardType: TextInputType.number,
                inputFormatters: [
                  FilteringTextInputFormatter.allow(RegExp(r'[\d.]')),
                ],
                decoration: const InputDecoration(hintText: '例如 7.5'),
              ),
              const SizedBox(height: 8),
              _RatingField(
                label: '压力自评（1-5，选填）',
                value: _stress,
                onChanged: (v) => setState(() => _stress = v),
              ),
              const SizedBox(height: 8),
              _RatingField(
                label: '精力自评（1-5，选填）',
                value: _energy,
                onChanged: (v) => setState(() => _energy = v),
              ),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  onPressed: _saving ? null : _saveCheckin,
                  child: Text(_saving ? '保存中…' : '保存打卡'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 20),
          if (_calendarVisible)
            _calendarCard()
          else
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () {
                  setState(() => _calendarVisible = true);
                  _load();
                },
                style: TextButton.styleFrom(
                  visualDensity: VisualDensity.compact,
                  padding: const EdgeInsets.symmetric(horizontal: 10),
                ),
                icon: const Icon(
                  Icons.calendar_month_outlined,
                  size: 16,
                  color: sage,
                ),
                label: const Text(
                  '打开日历',
                  style: TextStyle(fontSize: 13, color: sage),
                ),
              ),
            ),
          const SizedBox(height: 20),
          _recordsSection(),
          const SizedBox(height: 22),
          const Text(
            '拍照识别由多模态模型完成，识别结果需你确认后才会写入记录；碳足迹估算尚未接通。',
            style: TextStyle(fontSize: 12, color: sage, height: 1.8),
          ),
        ],
      ],
    ),
  );

  Widget _suggestionCard(MealImageSuggestion suggestion) {
    final ok = suggestion.status == 'ok' && suggestion.items.isNotEmpty;
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: mint,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: line),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const BrandLogo(size: 20),
              const SizedBox(width: 8),
              const Text(
                '交我衡',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  color: forest,
                ),
              ),
              const SizedBox(width: 6),
              _pill(ok ? 'AI 识别结果' : '这次没认出来', Colors.white, sage),
            ],
          ),
          const SizedBox(height: 8),
          if (ok) ...[
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final item in suggestion.items)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 4,
                    ),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(999),
                      border: Border.all(color: line),
                    ),
                    child: Text(item, style: const TextStyle(fontSize: 13)),
                  ),
              ],
            ),
            if (suggestion.energy_min_kcal != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  '整餐估算 ${suggestion.energy_min_kcal!.round()}-${suggestion.energy_max_kcal!.round()} kcal · 模型 ${suggestion.model_version ?? ''}',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              ),
            const SizedBox(height: 4),
            const Text(
              '识别结果由模型估算，请核对后再记录。',
              style: TextStyle(fontSize: 11, color: sage),
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                FilledButton.icon(
                  onPressed: _saving ? null : _confirmSuggestion,
                  icon: const Icon(Icons.check, size: 16),
                  label: const Text('记下这一餐'),
                ),
                const SizedBox(width: 8),
                TextButton(
                  onPressed: _saving
                      ? null
                      : () => setState(() => _suggestion = null),
                  child: const Text('不用了'),
                ),
              ],
            ),
          ] else ...[
            Text(
              suggestion.note ?? '这次没有识别出食物，可以再拍一张更清楚的照片，或直接手动填写。',
              style: const TextStyle(fontSize: 13, height: 1.6),
            ),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton(
                onPressed: () => setState(() => _suggestion = null),
                child: const Text('知道了'),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _HealthEntry extends StatelessWidget {
  const _HealthEntry({
    required this.title,
    required this.subtitle,
    required this.icon,
    required this.children,
  });
  final String title, subtitle;
  final IconData icon;
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => Surface(
    padding: EdgeInsets.zero,
    child: Theme(
      data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
      child: ExpansionTile(
        key: PageStorageKey(title),
        maintainState: true,
        tilePadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
        childrenPadding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
        // 注意：不要用 expandedCrossAxisAlignment: stretch —— 与条件插入的
        // TextField 组合会把输入框纵向撑满剩余空间（交互后才触发的布局 bug）。
        leading: CircleAvatar(
          backgroundColor: mint,
          child: Icon(icon, size: 20, color: forest),
        ),
        title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text(
          subtitle,
          style: const TextStyle(fontSize: 12, color: muted),
        ),
        expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
        children: children,
      ),
    ),
  );
}
