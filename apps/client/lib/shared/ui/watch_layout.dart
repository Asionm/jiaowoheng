import 'package:material_ui/material_ui.dart';

class WatchLayout extends InheritedWidget {
  const WatchLayout({required this.enabled, required super.child, super.key});
  final bool enabled;
  static bool of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<WatchLayout>()?.enabled ??
      false;
  @override
  bool updateShouldNotify(WatchLayout oldWidget) =>
      enabled != oldWidget.enabled;
}
