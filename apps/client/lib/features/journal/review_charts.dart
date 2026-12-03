import 'dart:math' as math;

import 'package:fl_chart/fl_chart.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/api/contracts.dart';
import '../../shared/ui/components.dart';

/// 回顾图表统一配色：健康（浅绿）/计划（深绿）/其他（暖橙）。
const reviewHealthColor = Color(0xff8fbea1);
const reviewPlanColor = forest;
const reviewOtherColor = Color(0xffe0a45c);
const reviewEnergyColor = Color(0xffe0a45c);
const reviewSleepColor = Color(0xff6f9fb5);

const _chartCurve = Curves.easeOutCubic;
const _chartDuration = Duration(milliseconds: 550);

Widget _axisText(String text) =>
    Text(text, style: const TextStyle(fontSize: 10, color: muted));

FlTitlesData _titles(List<String> labels, {required double interval}) =>
    FlTitlesData(
      show: true,
      topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
      rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
      leftTitles: AxisTitles(
        sideTitles: SideTitles(
          showTitles: true,
          reservedSize: 26,
          interval: interval,
          getTitlesWidget: (value, _) => _axisText(value.round().toString()),
        ),
      ),
      bottomTitles: AxisTitles(
        sideTitles: SideTitles(
          showTitles: true,
          interval: 1,
          reservedSize: 30,
          getTitlesWidget: (value, meta) {
            final index = value.round();
            if (index < 0 || index >= labels.length) {
              return const SizedBox.shrink();
            }
            return SideTitleWidget(meta: meta, child: _axisText(labels[index]));
          },
        ),
      ),
    );

FlGridData _grid({required double interval}) => FlGridData(
  show: true,
  drawVerticalLine: false,
  horizontalInterval: interval,
  getDrawingHorizontalLine: (_) => const FlLine(color: line, strokeWidth: 1),
);

/// 七天记录构成：健康/计划/其他堆叠柱状图，一眼看出节奏与分布。
class ReviewStackedBars extends StatelessWidget {
  const ReviewStackedBars({
    required this.days,
    required this.labels,
    super.key,
  });
  final List<DayPoint> days;
  final List<String> labels;

  @override
  Widget build(BuildContext context) {
    final max = days.fold<int>(
      1,
      (m, d) => math.max(m, d.health + d.planning + d.other),
    );
    final top = max <= 4 ? 4.0 : (max + 1).toDouble();
    final interval = top <= 4 ? 1.0 : (top / 3).roundToDouble();
    return SizedBox(
      height: 190,
      child: BarChart(
        BarChartData(
          maxY: top,
          alignment: BarChartAlignment.spaceAround,
          barTouchData: BarTouchData(enabled: true),
          titlesData: _titles(labels, interval: interval),
          gridData: _grid(interval: interval),
          borderData: FlBorderData(show: false),
          barGroups: [
            for (var i = 0; i < days.length; i++)
              BarChartGroupData(
                x: i,
                barRods: [
                  BarChartRodData(
                    toY: (days[i].health + days[i].planning + days[i].other)
                        .toDouble(),
                    width: 18,
                    borderRadius: BorderRadius.circular(5),
                    rodStackItems: [
                      if (days[i].health > 0)
                        BarChartRodStackItem(
                          0,
                          days[i].health.toDouble(),
                          reviewHealthColor,
                        ),
                      if (days[i].planning > 0)
                        BarChartRodStackItem(
                          days[i].health.toDouble(),
                          (days[i].health + days[i].planning).toDouble(),
                          reviewPlanColor,
                        ),
                      if (days[i].other > 0)
                        BarChartRodStackItem(
                          (days[i].health + days[i].planning).toDouble(),
                          (days[i].health + days[i].planning + days[i].other)
                              .toDouble(),
                          reviewOtherColor,
                        ),
                    ],
                  ),
                ],
              ),
          ],
        ),
        duration: _chartDuration,
        curve: _chartCurve,
      ),
    );
  }
}

enum ReviewTrendMetric { exercise, energy, sleep }

extension on ReviewTrendMetric {
  String get label => switch (this) {
    ReviewTrendMetric.exercise => '运动分钟',
    ReviewTrendMetric.energy => '饮食热量',
    ReviewTrendMetric.sleep => '睡眠小时',
  };
  String get unit => switch (this) {
    ReviewTrendMetric.exercise => '分钟',
    ReviewTrendMetric.energy => '千卡',
    ReviewTrendMetric.sleep => '小时',
  };
  Color get color => switch (this) {
    ReviewTrendMetric.exercise => forest,
    ReviewTrendMetric.energy => reviewEnergyColor,
    ReviewTrendMetric.sleep => reviewSleepColor,
  };
  double? value(DayPoint day) => switch (this) {
    ReviewTrendMetric.exercise =>
      day.exercise_minutes > 0 ? day.exercise_minutes.toDouble() : null,
    ReviewTrendMetric.energy =>
      day.energy_kcal > 0 ? day.energy_kcal.toDouble() : null,
    ReviewTrendMetric.sleep => day.sleep_hours,
  };
}

/// 单条健康趋势线：没有记录的日期留空断开，不把缺失画成 0。
class ReviewTrendLine extends StatelessWidget {
  const ReviewTrendLine({
    required this.days,
    required this.labels,
    required this.metric,
    super.key,
  });
  final List<DayPoint> days;
  final List<String> labels;
  final ReviewTrendMetric metric;

  @override
  Widget build(BuildContext context) {
    final spots = <FlSpot>[];
    for (var i = 0; i < days.length; i++) {
      final value = metric.value(days[i]);
      if (value != null) spots.add(FlSpot(i.toDouble(), value));
    }
    if (spots.isEmpty) {
      return SizedBox(
        height: 150,
        child: Center(
          child: Text(
            '暂无${metric.label}记录',
            style: const TextStyle(fontSize: 12, color: muted),
          ),
        ),
      );
    }
    final peak = spots.fold<double>(0, (m, s) => math.max(m, s.y));
    final top = metric == ReviewTrendMetric.sleep
        ? math.max(10.0, peak * 1.2)
        : math.max(10.0, peak * 1.25);
    final interval = (top / 3).roundToDouble();
    final color = metric.color;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.only(left: 4, bottom: 2),
          child: Text(
            '${metric.label} · $peak ${metric.unit}（峰值）',
            style: const TextStyle(fontSize: 12, color: muted),
          ),
        ),
        SizedBox(
          height: 150,
          child: LineChart(
            LineChartData(
              minY: 0,
              maxY: top,
              lineTouchData: LineTouchData(enabled: true),
              titlesData: _titles(labels, interval: interval),
              gridData: _grid(interval: interval),
              borderData: FlBorderData(show: false),
              lineBarsData: [
                LineChartBarData(
                  spots: spots,
                  isCurved: true,
                  preventCurveOverShooting: true,
                  color: color,
                  barWidth: 2.5,
                  isStrokeCapRound: true,
                  dotData: FlDotData(
                    show: true,
                    getDotPainter: (spot, percent, bar, index) =>
                        FlDotCirclePainter(
                          radius: 3,
                          color: Colors.white,
                          strokeWidth: 2,
                          strokeColor: color,
                        ),
                  ),
                  belowBarData: BarAreaData(
                    show: true,
                    color: color.withValues(alpha: 0.14),
                  ),
                ),
              ],
            ),
            duration: _chartDuration,
            curve: _chartCurve,
          ),
        ),
      ],
    );
  }
}

/// 环图的一个切片：数值、颜色与图例文字。
typedef ReviewSlice = ({int value, Color color, String label});

/// 通用构成环图：周报用它看记录来源，日报用它看健康记录类型。
class ReviewDonut extends StatelessWidget {
  const ReviewDonut({required this.slices, super.key});
  final List<ReviewSlice> slices;

  @override
  Widget build(BuildContext context) {
    final total = slices.fold<int>(0, (sum, item) => sum + item.value);
    if (total == 0) {
      return const SizedBox(
        height: 130,
        child: Center(
          child: Text(
            '还没有可展示的记录',
            style: TextStyle(fontSize: 12, color: muted),
          ),
        ),
      );
    }
    return Column(
      children: [
        SizedBox(
          height: 160,
          child: PieChart(
            PieChartData(
              sectionsSpace: 2,
              centerSpaceRadius: 36,
              startDegreeOffset: -90,
              sections: [
                for (final item in slices.where((item) => item.value > 0))
                  PieChartSectionData(
                    value: item.value.toDouble(),
                    color: item.color,
                    radius: 40,
                    title: '${(item.value / total * 100).round()}%',
                    titleStyle: const TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w700,
                      color: Colors.white,
                    ),
                  ),
              ],
            ),
            duration: _chartDuration,
            curve: _chartCurve,
          ),
        ),
        const SizedBox(height: 2),
        Text('共 $total 条', style: const TextStyle(fontSize: 12, color: muted)),
        const SizedBox(height: 8),
        ReviewLegend([
          for (final item in slices)
            (color: item.color, label: '${item.label} ${item.value}'),
        ]),
      ],
    );
  }
}

/// 图例：统一给柱状图与环图使用。
class ReviewLegend extends StatelessWidget {
  const ReviewLegend(this.items, {super.key});
  final List<({Color color, String label})> items;

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 12,
    runSpacing: 6,
    alignment: WrapAlignment.center,
    children: [
      for (final item in items)
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 8,
              height: 8,
              decoration: BoxDecoration(
                color: item.color,
                shape: BoxShape.circle,
              ),
            ),
            const SizedBox(width: 4),
            _axisText(item.label),
          ],
        ),
    ],
  );
}
