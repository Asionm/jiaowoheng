import 'package:material_ui/material_ui.dart';
import 'package:uuid/uuid.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'swipe_deck.dart';

class DiscoveryView extends StatefulWidget {
  const DiscoveryView({
    required this.api,
    this.templateId,
    this.onAdopted,
    super.key,
  });
  final ApiClient api;
  final String? templateId;
  final VoidCallback? onAdopted;
  @override
  State<DiscoveryView> createState() => _DiscoveryViewState();
}

class _DiscoveryViewState extends State<DiscoveryView> {
  static const topics = {
    '': '全部',
    'english': '英语',
    'reading': '阅读',
    'running': '跑步',
    'strength': '力量训练',
    'hiking': '徒步',
    'study': '学习',
  };
  List<Recommendation> _items = [];
  String _topic = '';
  String? _error;
  bool _loading = true;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _load();
    if (widget.templateId != null) {
      WidgetsBinding.instance.addPostFrameCallback(
        (_) => _openId(widget.templateId!),
      );
    }
  }

  @override
  void didUpdateWidget(DiscoveryView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.templateId != null &&
        widget.templateId != oldWidget.templateId) {
      WidgetsBinding.instance.addPostFrameCallback(
        (_) => _openId(widget.templateId!),
      );
    }
  }

  Future<void> _load() async {
    final generation = ++_generation;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final rows = await widget.api.list(
        '/agent/recommendations?limit=30&topic=$_topic',
      );
      if (mounted && generation == _generation) {
        setState(
          () => _items = rows
              .map((v) => Recommendation.fromJson(v as Map<String, dynamic>))
              .toList(),
        );
      }
    } catch (e) {
      if (mounted && generation == _generation) setState(() => _error = '$e');
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
      }
    }
  }

  Future<void> _openId(String id) async {
    try {
      final item = Recommendation.fromJson(
        await widget.api.object('/agent/recommendations/$id'),
      );
      if (mounted) await _open(item);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _open(Recommendation item) async {
    final result = await openRecommendation(context, widget.api, item);
    if (!mounted) return;
    if (result != null) {
      notify(context, '清单已加入你的列表');
      widget.onAdopted?.call();
      await _load();
    }
  }

  Future<void> _feedback(Recommendation item, String decision) async {
    try {
      await widget.api.request(
        '/agent/recommendations/${item.id}/feedback',
        method: 'POST',
        body: {'decision': decision},
      );
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Row(
        children: [
          Expanded(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  for (final e in topics.entries)
                    Padding(
                      padding: const EdgeInsets.only(right: 8),
                      child: ChoiceChip(
                        label: Text(e.value),
                        selected: _topic == e.key,
                        showCheckmark: false,
                        onSelected: (_) {
                          setState(() => _topic = e.key);
                          _load();
                        },
                      ),
                    ),
                ],
              ),
            ),
          ),
          IconButton(
            tooltip: '刷新推荐',
            onPressed: _loading ? null : _load,
            icon: _loading
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.refresh),
          ),
        ],
      ),
      const SizedBox(height: 12),
      if (_error != null) ErrorNotice(_error!, retry: _load),
      if (_loading && _items.isEmpty)
        const Padding(
          padding: EdgeInsets.all(24),
          child: Center(child: CircularProgressIndicator()),
        ),
      if (!_loading && _items.isEmpty && _error == null)
        const EmptyState(
          icon: Icons.playlist_add_check,
          title: '先从自己的节奏开始',
          message: '当前分类的清单已处理，可换个兴趣看看。',
        ),
      if (_items.isNotEmpty)
        Expanded(
          child: RecommendationDeck(
            key: ValueKey(_items.map((r) => r.id).join(',')),
            items: _items,
            onOpen: _open,
            onFeedback: _feedback,
          ),
        ),
      const SizedBox(height: 8),
    ],
  );
}

Future<AdoptionResult?> openRecommendation(
  BuildContext context,
  ApiClient api,
  Recommendation item,
) {
  if (MediaQuery.sizeOf(context).width >= 720) {
    return showDialog<AdoptionResult>(
      context: context,
      builder: (_) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 640, maxHeight: 760),
          child: RecommendationDetail(api: api, item: item),
        ),
      ),
    );
  }
  return showModalBottomSheet<AdoptionResult>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (_) => FractionallySizedBox(
      heightFactor: .92,
      child: RecommendationDetail(api: api, item: item),
    ),
  );
}

class RecommendationDetail extends StatefulWidget {
  const RecommendationDetail({
    required this.api,
    required this.item,
    super.key,
  });
  final ApiClient api;
  final Recommendation item;
  @override
  State<RecommendationDetail> createState() => _RecommendationDetailState();
}

class _RecommendationDetailState extends State<RecommendationDetail> {
  late final _title = TextEditingController(
    text: widget.item.adoption_title.isEmpty
        ? widget.item.title
        : widget.item.adoption_title,
  );
  late final _names = widget.item.tasks
      .map((t) => TextEditingController(text: t.title))
      .toList();
  late final _steps = widget.item.tasks
      .map((t) => TextEditingController(text: t.steps.join('\n')))
      .toList();
  late final _selected = List<bool>.filled(widget.item.tasks.length, true);
  String _requestId = const Uuid().v4();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _title.dispose();
    for (final c in [..._names, ..._steps]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _adopt() async {
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final tasks = [
        for (var i = 0; i < _selected.length; i++)
          if (_selected[i])
            {
              'title': _names[i].text.trim(),
              'estimated_minutes': widget.item.tasks[i].estimated_minutes,
              'steps': _steps[i].text
                  .split('\n')
                  .map((s) => s.trim())
                  .where((s) => s.isNotEmpty)
                  .toList(),
            },
      ];
      if (_title.text.trim().isEmpty ||
          tasks.isEmpty ||
          tasks.any((t) => (t['title'] as String).isEmpty)) {
        throw const ApiException('请填写清单名称，并至少选择一项有效任务');
      }
      final result = AdoptionResult.fromJson(
        await widget.api.object(
          '/agent/recommendations/${widget.item.id}/adopt',
          method: 'POST',
          body: {
            'request_id': _requestId,
            'version': widget.item.version,
            'title': _title.text.trim(),
            'tasks': tasks,
          },
        ),
      );
      if (mounted) Navigator.pop(context, result);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
    child: Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 12, 8, 0),
          child: Row(
            children: [
              const Expanded(
                child: Text(
                  '清单详情',
                  style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
                ),
              ),
              IconButton(
                tooltip: '关闭详情',
                onPressed: _saving ? null : () => Navigator.pop(context),
                icon: const Icon(Icons.close),
              ),
            ],
          ),
        ),
        Expanded(
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              Text(widget.item.reason),
              const SizedBox(height: 16),
              TextField(
                controller: _title,
                enabled: !_saving,
                maxLength: 200,
                onChanged: (_) => _requestId = const Uuid().v4(),
                decoration: const InputDecoration(labelText: '清单名称'),
              ),
              for (var i = 0; i < _names.length; i++)
                Padding(
                  padding: const EdgeInsets.only(bottom: 14),
                  child: Surface(
                    child: Column(
                      children: [
                        CheckboxListTile(
                          contentPadding: EdgeInsets.zero,
                          value: _selected[i],
                          title: Text(
                            '任务 ${i + 1} · ${widget.item.tasks[i].estimated_minutes} 分钟',
                          ),
                          onChanged: _saving
                              ? null
                              : (v) => setState(() {
                                  _selected[i] = v!;
                                  _requestId = const Uuid().v4();
                                }),
                        ),
                        TextField(
                          controller: _names[i],
                          enabled: !_saving && _selected[i],
                          maxLength: 200,
                          onChanged: (_) => _requestId = const Uuid().v4(),
                          decoration: const InputDecoration(labelText: '任务内容'),
                        ),
                        TextField(
                          controller: _steps[i],
                          enabled: !_saving && _selected[i],
                          minLines: 2,
                          maxLines: 6,
                          onChanged: (_) => _requestId = const Uuid().v4(),
                          decoration: const InputDecoration(
                            labelText: '步骤，每行一项',
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              if (_error != null) ErrorNotice(_error!),
            ],
          ),
        ),
        Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            12,
            20,
            16 + MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: _saving ? null : _adopt,
              icon: const Icon(Icons.playlist_add),
              label: Text(_saving ? '正在加入…' : '加入我的列表'),
            ),
          ),
        ),
      ],
    ),
  );
}
