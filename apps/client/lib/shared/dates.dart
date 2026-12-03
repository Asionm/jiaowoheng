import 'package:timezone/timezone.dart' as tz;

DateTime userNow(String timezone) =>
    tz.TZDateTime.now(tz.getLocation(timezone));
String dayKey(DateTime day) =>
    '${day.year}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';
String clockLabel(String iso, String timezone) {
  final time = tz.TZDateTime.from(
    DateTime.parse(iso),
    tz.getLocation(timezone),
  );
  return '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';
}
