import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';

class PortraitSummary extends StatefulWidget {
  const PortraitSummary({required this.api, this.refreshToken = 0, super.key});
  final ApiClient api;
  final int refreshToken;
  @override
  State<PortraitSummary> createState() => _PortraitSummaryState();
}

class _PortraitSummaryState extends State<PortraitSummary> {
  List<PortraitFact> _facts = [];
  String? _error;
  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(PortraitSummary oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.refreshToken != widget.refreshToken) _load();
  }

  Future<void> _load() async {
    try {
      final rows = await widget.api.list('/agent/portrait');
      if (mounted) {
        setState(() {
          _facts = rows
              .map((v) => PortraitFact.fromJson(v as Map<String, dynamic>))
              .toList();
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  Widget build(BuildContext context) => Surface(
    color: mint,
    child: InkWell(
      borderRadius: BorderRadius.circular(20),
      onTap: () async {
        await Navigator.push<void>(
          context,
          MaterialPageRoute(builder: (_) => PortraitPage(api: widget.api)),
        );
        if (mounted) _load();
      },
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.auto_awesome_outlined, color: forest),
              SizedBox(width: 8),
              Expanded(
                child: Text(
                  '我的画像',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                ),
              ),
              Icon(Icons.chevron_right),
            ],
          ),
          const SizedBox(height: 12),
          Text(
            _facts.isEmpty
                ? '选择数据来源，或亲手写下兴趣与目标'
                : _facts
                      .where((f) => f.category == 'interest')
                      .map((f) => f.content)
                      .toSet()
                      .take(3)
                      .join(' · '),
          ),
          for (final goal in _facts.where((f) => f.category == 'goal').take(1))
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text(goal.content),
            ),
          if (_facts.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                '更新于 ${_facts.first.updated_at.substring(0, 10)}',
                style: const TextStyle(color: muted, fontSize: 12),
              ),
            ),
          if (_error != null)
            Text(_error!, style: const TextStyle(color: muted, fontSize: 12)),
        ],
      ),
    ),
  );
}

class PortraitPage extends StatefulWidget {
  const PortraitPage({required this.api, super.key});
  final ApiClient api;
  @override
  State<PortraitPage> createState() => _PortraitPageState();
}

class _PortraitPageState extends State<PortraitPage> {
  List<PortraitFact> _facts = [];
  String? _error;
  bool _busy = false;
  static const categories = {
    'interest': '兴趣爱好',
    'goal': '当前目标',
    'time': '时间偏好',
    'observation': '生活记录观察',
  };
  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool rebuild = false}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final rows = await widget.api.list(
        '/agent/portrait${rebuild ? '/rebuild' : ''}',
        method: rebuild ? 'POST' : 'GET',
      );
      if (mounted) {
        setState(
          () => _facts = rows
              .map((v) => PortraitFact.fromJson(v as Map<String, dynamic>))
              .toList(),
        );
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _edit(String category, [PortraitFact? fact]) async {
    final content = TextEditingController(text: fact?.content ?? '');
    final minutes = TextEditingController(
      text: '${fact?.attributes['minutes'] ?? 30}',
    );
    int priority = (fact?.attributes['priority'] as num?)?.toInt() ?? 1;
    String period = fact?.attributes['time_period'] as String? ?? 'flexible';
    final saved = await showDialog<bool>(
      context: context,
      builder: (_) => StatefulBuilder(
        builder: (context, localSetState) => AlertDialog(
          title: Text('${fact == null ? '添加' : '纠正'}${categories[category]}'),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: content,
                  maxLength: 200,
                  decoration: const InputDecoration(labelText: '内容'),
                  autofocus: true,
                ),
                if (category == 'time') ...[
                  DropdownButtonFormField<String>(
                    initialValue: period,
                    decoration: const InputDecoration(labelText: '常用时段'),
                    items: const [
                      DropdownMenuItem(value: 'morning', child: Text('上午')),
                      DropdownMenuItem(value: 'afternoon', child: Text('下午')),
                      DropdownMenuItem(value: 'evening', child: Text('晚间')),
                      DropdownMenuItem(value: 'flexible', child: Text('灵活安排')),
                    ],
                    onChanged: (value) => localSetState(() => period = value!),
                  ),
                  TextField(
                    controller: minutes,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: '单次可用分钟，5—240',
                    ),
                  ),
                ],
                if (category == 'goal')
                  DropdownButtonFormField<int>(
                    initialValue: priority,
                    decoration: const InputDecoration(labelText: '优先级'),
                    items: [
                      for (var i = 1; i <= 3; i++)
                        DropdownMenuItem(
                          value: i,
                          child: Text(['普通', '重要', '优先'][i - 1]),
                        ),
                    ],
                    onChanged: (value) =>
                        localSetState(() => priority = value!),
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('取消'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('保存'),
            ),
          ],
        ),
      ),
    );
    if (saved == true) {
      try {
        await widget.api.object(
          '/agent/portrait${fact == null ? '' : '/facts/${fact.id}'}',
          method: fact == null ? 'POST' : 'PATCH',
          body: {
            'category': category,
            'content': content.text.trim(),
            'feature_key': 'custom',
            'priority': priority,
            if (category == 'time') 'minutes': int.tryParse(minutes.text),
            if (category == 'time') 'time_period': period,
          },
        );
        await _load();
      } catch (e) {
        if (mounted) setState(() => _error = '$e');
      }
    }
    content.dispose();
    minutes.dispose();
  }

  Future<void> _delete(PortraitFact fact) async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: const Text('删除这条画像？'),
        content: Text('删除「${fact.content}」并记住这次选择。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('删除'),
          ),
        ],
      ),
    );
    if (accepted != true) return;
    try {
      await widget.api.request(
        '/agent/portrait/facts/${fact.id}',
        method: 'DELETE',
      );
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('我的画像'),
      actions: [
        IconButton(
          tooltip: '根据授权记录更新',
          onPressed: _busy ? null : () => _load(rebuild: true),
          icon: const Icon(Icons.refresh),
        ),
      ],
    ),
    body: Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 800),
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const Text(
              '每条画像都可纠正和删除。自动提取项可展开查看依据。',
              style: TextStyle(color: muted, height: 1.7),
            ),
            if (_busy) const LinearProgressIndicator(),
            if (_error != null) ErrorNotice(_error!, retry: _load),
            for (final category in categories.entries) ...[
              Row(
                children: [
                  Expanded(child: SectionHeading(category.value)),
                  IconButton(
                    tooltip: '添加${category.value}',
                    onPressed: _busy ? null : () => _edit(category.key),
                    icon: const Icon(Icons.add),
                  ),
                ],
              ),
              if (!_facts.any((f) => f.category == category.key))
                const Text('还没有记录，可添加或更新授权画像。', style: TextStyle(color: muted)),
              for (final fact in _facts.where(
                (f) => f.category == category.key,
              ))
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: Surface(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          fact.content,
                          style: const TextStyle(
                            fontSize: 17,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                        const SizedBox(height: 4),
                        if (fact.category == 'time')
                          Text(
                            '${const {'morning': '上午', 'afternoon': '下午', 'evening': '晚间', 'flexible': '灵活安排'}[fact.attributes['time_period']] ?? '灵活安排'} · 单次 ${fact.attributes['minutes'] ?? 30} 分钟',
                          ),
                        Text(
                          fact.manual
                              ? '本人填写或纠正'
                              : '根据${fact.evidence.map((e) => const {'portrait:chat': '聊天记录', 'portrait:planning': '计划记录', 'portrait:health': '健康记录', 'portrait:external': '外部样例'}[e['scope']] ?? '授权记录').toSet().join('、')}提取',
                          style: const TextStyle(fontSize: 12, color: muted),
                        ),
                        ExpansionTile(
                          tilePadding: EdgeInsets.zero,
                          title: const Text(
                            '查看依据',
                            style: TextStyle(fontSize: 13),
                          ),
                          children: [
                            for (final evidence in fact.evidence)
                              ListTile(
                                contentPadding: EdgeInsets.zero,
                                title: Text('${evidence['text'] ?? ''}'),
                                subtitle: Text(
                                  '${const {'portrait:chat': '聊天记录', 'portrait:planning': '计划记录', 'portrait:health': '健康记录', 'portrait:external': '外部样例'}[evidence['scope']] ?? '本人填写'} · ${evidence['occurred_at'] ?? ''}',
                                ),
                              ),
                          ],
                        ),
                        Wrap(
                          spacing: 8,
                          children: [
                            TextButton(
                              onPressed: () => _edit(category.key, fact),
                              child: const Text('纠正'),
                            ),
                            TextButton(
                              onPressed: () => _delete(fact),
                              child: const Text('删除'),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ],
        ),
      ),
    ),
  );
}

class PersonalizationSettings extends StatefulWidget {
  const PersonalizationSettings({required this.api, this.onChanged, super.key});
  final ApiClient api;
  final VoidCallback? onChanged;
  @override
  State<PersonalizationSettings> createState() =>
      _PersonalizationSettingsState();
}

class _PersonalizationSettingsState extends State<PersonalizationSettings> {
  List<ConsentState> _consents = [];
  bool _busy = false;
  String? _error;
  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final rows = await widget.api.list('/me/consents');
      if (mounted) {
        setState(
          () => _consents = rows
              .map((v) => ConsentState.fromJson(v as Map<String, dynamic>))
              .toList(),
        );
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _change(ConsentState item, bool enabled) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final rows = await widget.api.list(
        '/me/consents/${Uri.encodeComponent(item.scope)}',
        method: 'PATCH',
        body: {'enabled': enabled, 'version': item.version},
      );
      if (mounted) {
        setState(
          () => _consents = rows
              .map((v) => ConsentState.fromJson(v as Map<String, dynamic>))
              .toList(),
        );
      }
      await widget.api.list('/agent/portrait/rebuild', method: 'POST');
      widget.onChanged?.call();
    } catch (e) {
      if (mounted) {
        setState(() => _error = '$e');
        await _load();
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Surface(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          '画像与推荐',
          style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
        ),
        const SizedBox(height: 8),
        const Text(
          '按来源选择用途，参与共性提炼单独授权。',
          style: TextStyle(color: muted, fontSize: 12),
        ),
        for (final item in _consents)
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(item.label, style: const TextStyle(fontSize: 14)),
            value: item.enabled,
            onChanged: _busy ? null : (v) => _change(item, v),
          ),
        if (_error != null) ErrorNotice(_error!, retry: _load),
      ],
    ),
  );
}
