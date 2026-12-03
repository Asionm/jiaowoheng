import 'package:material_ui/material_ui.dart';

import '../../shared/ui/components.dart';

List<DateTime> calendarDays(DateTime selected, String mode) {
  final first = DateTime(selected.year, selected.month);
  final leading = first.weekday - 1;
  final count = leading + DateTime(first.year, first.month + 1, 0).day;
  final week = mode == 'week';
  final start = week
      ? DateTime(
          selected.year,
          selected.month,
          selected.day - selected.weekday + 1,
        )
      : DateTime(first.year, first.month, 1 - leading);
  return List.generate(
    week ? 7 : (count > 35 ? 42 : 35),
    (index) => DateTime(start.year, start.month, start.day + index),
  );
}

/// V8 的日期网格；周、月使用同一日期按钮与选择状态。
class TaskCalendar extends StatelessWidget {
  const TaskCalendar({
    required this.selectedDay,
    required this.today,
    required this.mode,
    required this.countByDay,
    required this.onSelectDay,
    required this.onModeChanged,
    required this.onNavigate,
    required this.onToday,
    required this.onShowPeriod,
    this.badges = const [],
    super.key,
  });

  final DateTime selectedDay, today;
  final String mode;
  final Map<DateTime, int> countByDay;
  final ValueChanged<DateTime> onSelectDay;
  final ValueChanged<String> onModeChanged;
  final ValueChanged<int> onNavigate;
  final VoidCallback onToday;
  final VoidCallback onShowPeriod;
  final List<Widget> badges;

  bool _sameDay(DateTime a, DateTime b) =>
      a.year == b.year && a.month == b.month && a.day == b.day;

  @override
  Widget build(BuildContext context) {
    final week = mode == 'week';
    final days = calendarDays(selectedDay, mode);
    final cells = days.length;
    final navigationStyle = TextButton.styleFrom(
      backgroundColor: canvas,
      foregroundColor: forest,
      minimumSize: const Size(36, 36),
      padding: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(9),
        side: const BorderSide(color: line),
      ),
    );
    return Surface(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            runSpacing: 4,
            children: [
              Tooltip(
                message: week ? '查看整周待办' : '查看整月待办',
                child: TextButton.icon(
                  onPressed: onShowPeriod,
                  style: TextButton.styleFrom(
                    padding: EdgeInsets.zero,
                    foregroundColor: forest,
                  ),
                  icon: const Icon(Icons.format_list_bulleted, size: 15),
                  label: Text(
                    '${selectedDay.year}年${selectedDay.month}月',
                    style: const TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  // 右上角先放「今天 N」计数徽标，再放翻页按钮。
                  for (final badge in badges) ...[
                    badge,
                    const SizedBox(width: 6),
                  ],
                  IconButton(
                    style: navigationStyle,
                    tooltip: week ? '上一周' : '上个月',
                    onPressed: () => onNavigate(-1),
                    icon: const Icon(Icons.chevron_left, size: 20),
                  ),
                  Tooltip(
                    message: '回到今天',
                    child: TextButton(
                      style: navigationStyle,
                      onPressed: onToday,
                      child: const Text('今'),
                    ),
                  ),
                  IconButton(
                    style: navigationStyle,
                    tooltip: week ? '下一周' : '下个月',
                    onPressed: () => onNavigate(1),
                    icon: const Icon(Icons.chevron_right, size: 20),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 8),
          PageTabs(
            labels: const ['月视图', '周视图'],
            selected: week ? 1 : 0,
            onSelected: (value) => onModeChanged(value == 0 ? 'month' : 'week'),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              for (final label in const ['一', '二', '三', '四', '五', '六', '日'])
                Expanded(
                  child: Center(
                    child: Text(
                      label,
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 4),
          for (var row = 0; row < cells ~/ 7; row++)
            Row(
              children: [
                for (var column = 0; column < 7; column++)
                  Expanded(child: _cell(days[row * 7 + column])),
              ],
            ),
        ],
      ),
    );
  }

  Widget _cell(DateTime day) {
    final selected = _sameDay(day, selectedDay);
    final isToday = _sameDay(day, today);
    final count = countByDay[day] ?? 0;
    final outside = day.month != selectedDay.month;
    final key =
        '${day.year}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';
    return Semantics(
      container: true,
      button: true,
      selected: selected,
      label: '选择日期：${day.year}年${day.month}月${day.day}日',
      value: count == 0 ? '没有待办' : '$count 项待办',
      onTap: () => onSelectDay(day),
      excludeSemantics: true,
      child: InkWell(
        key: ValueKey('calendar-date-$key'),
        borderRadius: BorderRadius.circular(10),
        onTap: () => onSelectDay(day),
        child: Container(
          constraints: const BoxConstraints(minHeight: 48),
          margin: const EdgeInsets.symmetric(vertical: 2, horizontal: 1),
          padding: const EdgeInsets.symmetric(vertical: 6),
          decoration: BoxDecoration(
            color: selected ? forest : Colors.transparent,
            borderRadius: BorderRadius.circular(10),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                '${day.day}',
                style: TextStyle(
                  fontSize: 14,
                  fontWeight: selected || isToday
                      ? FontWeight.w700
                      : FontWeight.w500,
                  color: selected
                      ? Colors.white
                      : outside
                      ? sage
                      : ink,
                ),
              ),
              const SizedBox(height: 5),
              Container(
                width: 4,
                height: 4,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: count == 0
                      ? Colors.transparent
                      : selected
                      ? Colors.white
                      : sage,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
