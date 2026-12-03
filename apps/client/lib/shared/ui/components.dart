import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'sound.dart';

const forest = Color(0xff285d4b);
const canvas = Color(0xfff8faf6);
const mint = Color(0xffecf5eb);
const sage = Color(0xff79a18a);
const ink = Color(0xff204638);
const muted = Color(0xff62796b);
const line = Color(0xffe4ece3);

/// 品牌 logo：深绿圆角方块 + 暖白两峰一谷波浪 + 橙色端点。
/// 几何与 `scripts/make_brand_assets.py`（及 web/brand.svg）保持一致，改动需三处同步。
class BrandLogo extends StatelessWidget {
  const BrandLogo({this.size = 36, super.key});
  final double size;
  @override
  Widget build(BuildContext context) =>
      CustomPaint(size: Size.square(size), painter: const _BrandLogoPainter());
}

class _BrandLogoPainter extends CustomPainter {
  const _BrandLogoPainter();
  @override
  void paint(Canvas canvas, Size size) {
    const design = 96.0;
    canvas.scale(size.width / design);
    canvas.drawRRect(
      RRect.fromRectAndRadius(
        const Rect.fromLTWH(0, 0, design, design),
        const Radius.circular(28),
      ),
      Paint()..color = forest,
    );
    final wave = Path()
      ..moveTo(24, 62)
      ..lineTo(38, 34)
      ..lineTo(52, 60)
      ..lineTo(67, 36);
    canvas.drawPath(
      wave,
      Paint()
        ..color = const Color(0xfff2ece2)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 7
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round,
    );
    canvas.drawCircle(
      const Offset(67, 36),
      6,
      Paint()..color = const Color(0xfff09a5a),
    );
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}

class PageTitle extends StatelessWidget {
  const PageTitle(this.kicker, this.title, this.subtitle, {super.key});
  final String kicker, title, subtitle;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          kicker,
          style: const TextStyle(
            fontSize: 12,
            letterSpacing: 1.4,
            color: sage,
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 8),
        Text(
          title,
          style: const TextStyle(
            fontSize: 24,
            height: 1.35,
            fontWeight: FontWeight.w700,
          ),
        ),
        Text(
          subtitle,
          style: const TextStyle(
            fontSize: 24,
            height: 1.35,
            color: sage,
            fontWeight: FontWeight.w700,
          ),
        ),
      ],
    ),
  );
}

class Surface extends StatelessWidget {
  const Surface({
    required this.child,
    this.color = Colors.white,
    this.onTap,
    this.gradient,
    this.padding = const EdgeInsets.all(16),
    super.key,
  });
  final Widget child;
  final Color color;
  final VoidCallback? onTap;
  final Gradient? gradient;
  final EdgeInsetsGeometry padding;
  @override
  Widget build(BuildContext context) => Material(
    color: color,
    borderRadius: BorderRadius.circular(20),
    clipBehavior: Clip.antiAlias,
    child: Ink(
      decoration: BoxDecoration(
        color: color,
        gradient: gradient,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: color == forest ? Colors.transparent : line),
      ),
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: padding,
          child: SizedBox(width: double.infinity, child: child),
        ),
      ),
    ),
  );
}

/// 统一的“框外小标签”：浮动 label 在卡片区会被裁剪，故表单统一用此风格。
class FieldLabel extends StatelessWidget {
  const FieldLabel(this.text, {super.key});
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 4),
    child: Text(text, style: const TextStyle(fontSize: 12, color: muted)),
  );
}

class SectionHeading extends StatelessWidget {
  const SectionHeading(this.title, {this.action, super.key});
  final String title;
  final Widget? action;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 24, bottom: 12),
    child: Row(
      children: [
        Expanded(
          child: Text(
            title,
            style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
          ),
        ),
        ?action,
      ],
    ),
  );
}

class EmptyState extends StatelessWidget {
  const EmptyState({
    required this.icon,
    required this.title,
    this.message = '',
    this.action,
    super.key,
  });
  final IconData icon;
  final String title, message;
  final Widget? action;
  @override
  Widget build(BuildContext context) => Surface(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Column(
        children: [
          CircleAvatar(
            radius: 24,
            backgroundColor: mint,
            child: Icon(icon, color: forest),
          ),
          const SizedBox(height: 12),
          Text(
            title,
            textAlign: TextAlign.center,
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
          if (message.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(
              message,
              textAlign: TextAlign.center,
              style: const TextStyle(color: muted, fontSize: 13, height: 1.6),
            ),
          ],
          if (action != null) ...[const SizedBox(height: 16), action!],
        ],
      ),
    ),
  );
}

class PageTabs extends StatelessWidget {
  const PageTabs({
    required this.labels,
    required this.selected,
    required this.onSelected,
    super.key,
  });
  final List<String> labels;
  final int selected;
  final ValueChanged<int> onSelected;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(4),
    decoration: BoxDecoration(
      color: const Color(0xffeaf0e8),
      borderRadius: BorderRadius.circular(14),
    ),
    child: Row(
      children: [
        for (var i = 0; i < labels.length; i++)
          Expanded(
            child: Semantics(
              selected: selected == i,
              child: AnimatedContainer(
                // 白色选中胶囊在标签间平滑移动，而不是瞬间跳变。
                duration: const Duration(milliseconds: 220),
                curve: Curves.easeOutCubic,
                decoration: BoxDecoration(
                  color: selected == i ? Colors.white : Colors.transparent,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: TextButton(
                  style: TextButton.styleFrom(
                    foregroundColor: selected == i ? forest : muted,
                    padding: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 12,
                    ),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(10),
                    ),
                  ),
                  onPressed: () {
                    unawaited(SoundFx.play(SoundEffect.tap));
                    onSelected(i);
                  },
                  child: Text(labels[i]),
                ),
              ),
            ),
          ),
      ],
    ),
  );
}

class ErrorNotice extends StatelessWidget {
  const ErrorNotice(this.message, {this.retry, super.key});
  final String message;
  final VoidCallback? retry;
  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.symmetric(vertical: 8),
    padding: const EdgeInsets.all(14),
    decoration: BoxDecoration(
      color: Theme.of(context).colorScheme.errorContainer
          .withValues(alpha: .45),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          message,
          style: TextStyle(color: Theme.of(context).colorScheme.error),
        ),
        if (retry != null)
          TextButton(onPressed: retry, child: const Text('重试')),
      ],
    ),
  );
}

void notify(BuildContext context, String message) {
  final messenger = ScaffoldMessenger.of(context);
  messenger.removeCurrentSnackBar();
  messenger.showSnackBar(
    SnackBar(
      content: Text(message),
      behavior: SnackBarBehavior.floating,
      margin: const EdgeInsets.fromLTRB(12, 0, 12, 100),
    ),
  );
}

/// 选择器的品牌化主题：白底圆角卡、森林绿主色、薄荷绿点缀。
Widget _pickerTheme(BuildContext context, Widget? child) {
  final scheme = Theme.of(context).colorScheme.copyWith(
    primary: forest,
    onPrimary: Colors.white,
    surface: Colors.white,
    onSurface: ink,
    secondary: mint,
    onSecondary: forest,
  );
  return Theme(
    data: Theme.of(context).copyWith(
      colorScheme: scheme,
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(foregroundColor: forest),
      ),
      datePickerTheme: DatePickerThemeData(
        backgroundColor: Colors.white,
        surfaceTintColor: Colors.transparent,
        elevation: 8,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        headerBackgroundColor: mint,
        headerForegroundColor: forest,
        headerHeadlineStyle: const TextStyle(
          fontSize: 26,
          fontWeight: FontWeight.w600,
        ),
        headerHelpStyle: const TextStyle(
          fontSize: 12,
          color: muted,
          fontWeight: FontWeight.w600,
        ),
        weekdayStyle: const TextStyle(fontSize: 12, color: muted),
        dayStyle: const TextStyle(fontSize: 14, color: ink),
        dayShape: const WidgetStatePropertyAll(CircleBorder()),
        todayForegroundColor: WidgetStatePropertyAll(forest),
        todayBorder: const BorderSide(color: forest),
        dayOverlayColor: WidgetStatePropertyAll(mint),
        yearOverlayColor: WidgetStatePropertyAll(mint),
        yearStyle: const TextStyle(fontSize: 14, color: ink),
        cancelButtonStyle: TextButton.styleFrom(foregroundColor: muted),
        confirmButtonStyle: FilledButton.styleFrom(
          backgroundColor: forest,
          foregroundColor: Colors.white,
        ),
      ),
      timePickerTheme: TimePickerThemeData(
        backgroundColor: Colors.white,
        elevation: 10,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        hourMinuteColor: mint,
        hourMinuteTextColor: forest,
        dayPeriodColor: mint,
        dayPeriodTextColor: forest,
        dialBackgroundColor: mint,
        dialHandColor: forest,
        dialTextColor: ink,
        cancelButtonStyle: TextButton.styleFrom(foregroundColor: muted),
        confirmButtonStyle: FilledButton.styleFrom(
          backgroundColor: forest,
          foregroundColor: Colors.white,
        ),
      ),
    ),
    child: child!,
  );
}

/// 品牌风格的日期选择器（默认 Material 弹窗配色与 App 不符）。
Future<DateTime?> showAppDatePicker({
  required BuildContext context,
  required DateTime initialDate,
  required DateTime firstDate,
  required DateTime lastDate,
}) => showDatePicker(
  context: context,
  initialDate: initialDate,
  firstDate: firstDate,
  lastDate: lastDate,
  builder: _pickerTheme,
);

/// 品牌风格的时间选择器。
Future<TimeOfDay?> showAppTimePicker({
  required BuildContext context,
  required TimeOfDay initialTime,
}) => showTimePicker(
  context: context,
  initialTime: initialTime,
  builder: _pickerTheme,
);

/// 品牌风格的底部弹层：白底、顶部圆角、自带拖拽把手。
Future<T?> showAppBottomSheet<T>({
  required BuildContext context,
  required WidgetBuilder builder,
  bool isScrollControlled = false,
}) => showModalBottomSheet<T>(
  context: context,
  isScrollControlled: isScrollControlled,
  backgroundColor: Colors.white,
  elevation: 12,
  shape: const RoundedRectangleBorder(
    borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
  ),
  showDragHandle: true,
  builder: builder,
);
