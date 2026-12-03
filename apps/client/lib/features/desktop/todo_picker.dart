import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';

Future<Task?> pickDesktopTodo(BuildContext context, ApiClient api) =>
    showAppBottomSheet<Task>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _TodoPicker(api: api),
    );

class _TodoPicker extends StatefulWidget {
  const _TodoPicker({required this.api});
  final ApiClient api;
  @override
  State<_TodoPicker> createState() => _TodoPickerState();
}

class _TodoPickerState extends State<_TodoPicker> {
  final _tasks = <Task>[];
  bool _loading = true, _more = true;
  String? _error;
  String _search = '';
  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final rows = await widget.api.list(
        '/planning/tasks?status=pending&limit=50&offset=${_tasks.length}',
      );
      if (!mounted) return;
      setState(() {
        _tasks.addAll(
          rows.map((v) => Task.fromJson(v as Map<String, dynamic>)),
        );
        _more = rows.length == 50;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    child: SizedBox(
      height: MediaQuery.sizeOf(context).height * .7,
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              '关联到待办',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              '关联后可以从待办查看历次执行，验收后再确认完成。',
              style: TextStyle(color: muted, fontSize: 12),
            ),
            const SizedBox(height: 16),
            TextField(
              decoration: const InputDecoration(
                hintText: '搜索已加载的待办',
                prefixIcon: Icon(Icons.search),
              ),
              onChanged: (v) => setState(() => _search = v.trim()),
            ),
            if (_error != null) ErrorNotice(_error!, retry: _load),
            const SizedBox(height: 12),
            Expanded(
              child: ListView(
                children: [
                  for (final task in _tasks.where(
                    (t) => t.title.contains(_search),
                  ))
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      leading: const Icon(
                        Icons.radio_button_unchecked,
                        color: sage,
                      ),
                      title: Text(task.title),
                      onTap: () => Navigator.pop(context, task),
                    ),
                  if (!_loading && _tasks.isEmpty)
                    const Text('没有未完成待办。可以先到计划页创建。'),
                  if (_loading)
                    const Center(child: CircularProgressIndicator()),
                  if (_more && !_loading)
                    TextButton(onPressed: _load, child: const Text('加载更多待办')),
                ],
              ),
            ),
          ],
        ),
      ),
    ),
  );
}
