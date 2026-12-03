import 'package:material_ui/material_ui.dart';

import 'components.dart';

ThemeData appTheme() => ThemeData(
  useMaterial3: true,
  colorScheme: ColorScheme.fromSeed(
    seedColor: forest,
    primary: forest,
    onSurface: ink,
    surface: canvas,
    outline: line,
    secondary: muted,
  ),
  scaffoldBackgroundColor: canvas,
  fontFamilyFallback: const [
    'Microsoft YaHei',
    'PingFang SC',
    'Noto Sans CJK SC',
  ],
  textTheme: const TextTheme(
    bodyLarge: TextStyle(fontSize: 16, height: 1.6, color: ink),
    bodyMedium: TextStyle(fontSize: 14, height: 1.6, color: ink),
    bodySmall: TextStyle(fontSize: 12, height: 1.5, color: muted),
    titleMedium: TextStyle(
      fontSize: 16,
      fontWeight: FontWeight.w600,
      color: ink,
    ),
  ),
  inputDecorationTheme: InputDecorationTheme(
    filled: true,
    fillColor: const Color(0xfff7faf6),
    hintStyle: const TextStyle(color: sage, fontSize: 14),
    border: OutlineInputBorder(
      borderRadius: BorderRadius.circular(12),
      borderSide: const BorderSide(color: line),
    ),
    enabledBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(12),
      borderSide: const BorderSide(color: line),
    ),
    focusedBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(12),
      borderSide: const BorderSide(color: forest, width: 1.5),
    ),
    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(
      minimumSize: const Size(48, 48),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      textStyle: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
    ),
  ),
  outlinedButtonTheme: OutlinedButtonThemeData(
    style: OutlinedButton.styleFrom(
      minimumSize: const Size(48, 48),
      side: const BorderSide(color: line),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
  ),
  textButtonTheme: TextButtonThemeData(
    style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
  ),
  chipTheme: ChipThemeData(
    side: const BorderSide(color: line),
    selectedColor: mint,
    backgroundColor: Colors.white,
    labelStyle: const TextStyle(fontSize: 13, color: ink),
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
  ),
  navigationBarTheme: const NavigationBarThemeData(
    height: 72,
    backgroundColor: Colors.white,
    indicatorColor: mint,
  ),
  dividerTheme: const DividerThemeData(color: line, thickness: 1),
);
