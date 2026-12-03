import 'package:material_ui/material_ui.dart';

import '../../shared/ui/components.dart';

const _options = [
  ('daily', '每天'),
  ('weekdays', '工作日'),
  ('weekly', '每周'),
  ('monthly', '每月'),
];

Widget taskRecurrenceField({
  String value = '',
  ValueChanged<String?>? onChanged,
  bool enabled = true,
}) => DropdownButtonFormField<String>(
  initialValue: value.isEmpty ? null : value,
  isExpanded: true,
  enabled: enabled,
  icon: const Icon(Icons.expand_more, size: 20, color: sage),
  dropdownColor: Colors.white,
  borderRadius: BorderRadius.circular(12),
  style: const TextStyle(fontSize: 14, color: ink),
  hint: const Text('不重复', style: TextStyle(fontSize: 14, color: sage)),
  decoration: const InputDecoration(),
  items: [
    const DropdownMenuItem(value: '', child: Text('不重复')),
    for (final (key, label) in _options)
      DropdownMenuItem(value: key, child: Text(label)),
  ],
  onChanged: onChanged,
);
