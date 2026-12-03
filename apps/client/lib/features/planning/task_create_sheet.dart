import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'task_recurrence_field.dart';

/// 只填名称即可保存；清单、重复和时长按需展开，仍使用同一待办接口。
class TaskCreateSheet extends StatefulWidget {
  const TaskCreateSheet({
    required this.api,
    required this.lists,
    required this.iso,
    required this.now,
    this.initialDue,
    this.initialListId,
    super.key,
  });

  final ApiClient api;
  final List<TaskList> lists;
  final String Function(DateTime) iso;
  final DateTime now;
  final DateTime? initialDue;
  final String? initialListId;

  @override
  State<TaskCreateSheet> createState() => _TaskCreateSheetState();
}

class _TaskCreateSheetState extends State<TaskCreateSheet> {
  final _title = TextEditingController();
  final _minutes = TextEditingController();
  late DateTime? _due = widget.initialDue;
  late String _listId = widget.initialListId ?? '';
  late bool _details = widget.initialListId != null;
  String _repeat = '';
  String? _error;
  bool _saving = false;

  @override
  void dispose() {
    _title.dispose();
    _minutes.dispose();
    super.dispose();
  }

  bool _isDay(int offset) {
    final day = DateTime(
      widget.now.year,
      widget.now.month,
      widget.now.day + offset,
    );
    return _due?.year == day.year &&
        _due?.month == day.month &&
        _due?.day == day.day;
  }

  void _setDay(int offset) => setState(() {
    _due = DateTime(
      widget.now.year,
      widget.now.month,
      widget.now.day + offset,
      23,
      59,
    );
  });

  Future<void> _pickDue() async {
    final picked = await showAppDatePicker(
      context: context,
      initialDate: _due ?? widget.now,
      firstDate: DateTime(widget.now.year - 1),
      lastDate: DateTime(widget.now.year + 3, 12, 31),
    );
    if (picked == null || !mounted) return;
    final time = await showAppTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(_due ?? DateTime(2000, 1, 1, 23, 59)),
    );
    if (time == null || !mounted) return;
    setState(
      () => _due = DateTime(
        picked.year,
        picked.month,
        picked.day,
        time.hour,
        time.minute,
      ),
    );
  }

  Future<void> _submit() async {
    final title = _title.text.trim();
    if (title.isEmpty || _saving) return;
    final minutesText = _minutes.text.trim();
    final minutes = int.tryParse(minutesText);
    if (minutesText.isNotEmpty &&
        (minutes == null || minutes < 1 || minutes > 1440)) {
      setState(() {
        _details = true;
        _error = '预计时长请填写 1–1440 之间的整数。';
      });
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final saved = await widget.api.object(
        '/planning/tasks',
        method: 'POST',
        body: {
          'title': title,
          'due_at': ?(_due == null ? null : widget.iso(_due!)),
          'estimated_minutes': ?minutes,
          if (_listId.isNotEmpty) 'list_id': _listId,
          'recurrence': ?(_repeat.isEmpty ? null : _repeat),
        },
      );
      if (mounted) Navigator.of(context).pop(Task.fromJson(saved));
    } catch (error) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = '保存失败：$error';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    top: false,
    child: SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(
        20,
        4,
        20,
        MediaQuery.of(context).viewInsets.bottom + 20,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  '新建待办',
                  style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
                ),
              ),
              IconButton(
                tooltip: '关闭',
                onPressed: _saving
                    ? null
                    : () => Navigator.of(context).pop(false),
                icon: const Icon(Icons.close, size: 20),
              ),
            ],
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _title,
            maxLength: 200,
            autofocus: true,
            enabled: !_saving,
            decoration: const InputDecoration(
              labelText: '待办名称',
              hintText: '例如：读一章书',
            ),
            textInputAction: TextInputAction.done,
            onSubmitted: (_) => _submit(),
          ),
          const SizedBox(height: 12),
          const FieldLabel('截止日期（选填）'),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              ChoiceChip(
                label: const Text('不设日期'),
                selected: _due == null,
                onSelected: _saving ? null : (_) => setState(() => _due = null),
              ),
              ChoiceChip(
                label: const Text('今天'),
                selected: _isDay(0),
                onSelected: _saving ? null : (_) => _setDay(0),
              ),
              ChoiceChip(
                label: const Text('明天'),
                selected: _isDay(1),
                onSelected: _saving ? null : (_) => _setDay(1),
              ),
              ActionChip(
                label: const Text('选择日期'),
                avatar: const Icon(Icons.calendar_month_outlined, size: 16),
                onPressed: _saving ? null : _pickDue,
              ),
            ],
          ),
          if (_due != null)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text(
                '截止：${_due!.year}/${_due!.month}/${_due!.day} ${_due!.hour.toString().padLeft(2, '0')}:${_due!.minute.toString().padLeft(2, '0')}',
                style: const TextStyle(fontSize: 12, color: muted),
              ),
            ),
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: _saving
                  ? null
                  : () => setState(() => _details = !_details),
              icon: Icon(
                _details ? Icons.expand_less : Icons.expand_more,
                size: 20,
              ),
              label: Text(_details ? '收起更多设置' : '更多设置'),
            ),
          ),
          if (_details) ...[
            const SizedBox(height: 4),
            const FieldLabel('预计时长（分钟，选填）'),
            TextField(
              controller: _minutes,
              keyboardType: TextInputType.number,
              enabled: !_saving,
              decoration: const InputDecoration(hintText: '例如 25'),
            ),
            if (widget.lists.isNotEmpty) ...[
              const SizedBox(height: 12),
              const FieldLabel('所属清单'),
              DropdownButtonFormField<String>(
                initialValue: _listId,
                isExpanded: true,
                items: [
                  const DropdownMenuItem(value: '', child: Text('不归入清单')),
                  for (final list in widget.lists)
                    DropdownMenuItem(value: list.id, child: Text(list.title)),
                ],
                onChanged: _saving
                    ? null
                    : (value) => setState(() => _listId = value ?? ''),
              ),
            ],
            const SizedBox(height: 12),
            const FieldLabel('重复'),
            taskRecurrenceField(
              value: _repeat,
              enabled: !_saving,
              onChanged: (value) => setState(() => _repeat = value ?? ''),
            ),
          ],
          if (_error != null) ...[
            const SizedBox(height: 12),
            Text(
              _error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ],
          const SizedBox(height: 16),
          ValueListenableBuilder(
            valueListenable: _title,
            builder: (context, value, _) => FilledButton(
              onPressed: _saving || value.text.trim().isEmpty ? null : _submit,
              child: Text(_saving ? '保存中…' : '添加待办'),
            ),
          ),
        ],
      ),
    ),
  );
}
