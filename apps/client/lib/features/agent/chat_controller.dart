part of 'agent.dart';

class AgentController extends ChangeNotifier {
  AgentController(this.api, {this.userId}) {
    draft.addListener(_scheduleDraftSave);
  }
  final ApiClient api;
  List<ExternalSignal> pendingSignals = [];
  List<ContextRef> inheritedRefs = [];
  List<ContextRef> _inFlightRefs = [];

  Future<void> loadSignal(String kind) async {
    if (busy) return;
    if (pendingSignals.length + inheritedRefs.length >= 5) {
      error = '每条消息最多附带 5 条样例记录';
      changed();
      return;
    }
    try {
      final row = ExternalSignal.fromJson(
        await api.object(
          '/integrations/demo/signals',
          method: 'POST',
          body: {'kind': kind},
        ),
      );
      pendingSignals.add(row);
      _scheduleDraftSave();
      changed();
    } catch (e) {
      error = '$e';
      changed();
    }
  }

  void clearSignals() {
    pendingSignals.clear();
    inheritedRefs.clear();
    _scheduleDraftSave();
    changed();
  }

  final String? userId;
  Timer? _draftTimer;
  Future<void> _draftWrites = Future.value();
  bool _draftRestored = false;
  Message? editingMessage;
  Map<String, dynamic>? _beforeEdit;
  Map<String, dynamic>? _failedDraft;
  String? actionsError;
  String? notice;
  String? _pendingMessageId;
  bool replyReceived = false;
  bool _stopped = false;
  Map<String, dynamic> _draftSnapshot() => {
    'signals': pendingSignals.map((s) => s.toJson()).toList(),
    'context_refs': inheritedRefs.map((r) => r.toJson()).toList(),
    'text': draft.text,
    'editing': editingMessage?.toJson(),
    'image': pendingImageBytes == null
        ? null
        : base64Encode(pendingImageBytes!),
    'mime': pendingImageMime,
  };

  void _applyDraft(Map<String, dynamic> value) {
    pendingSignals = ((value['signals'] ?? []) as List)
        .map((v) => ExternalSignal.fromJson(v as Map<String, dynamic>))
        .toList();
    inheritedRefs = ((value['context_refs'] ?? []) as List)
        .map((v) => ContextRef.fromJson(v as Map<String, dynamic>))
        .toList();
    editingMessage = value['editing'] == null
        ? null
        : Message.fromJson(value['editing'] as Map<String, dynamic>);
    pendingImageBytes = value['image'] == null
        ? null
        : base64Decode(value['image'] as String);
    pendingImageMime = value['mime'] as String?;
    draft.text = (value['text'] ?? '') as String;
    draft.selection = TextSelection.collapsed(offset: draft.text.length);
    _scheduleDraftSave();
    changed();
  }

  String? get _draftKey => userId == null
      ? null
      : 'jwh:chat-draft:${Uri.encodeComponent(api.baseUrl)}:$userId';

  void _scheduleDraftSave() {
    if (_disposed || _draftKey == null) return;
    _draftTimer?.cancel();
    _draftTimer = Timer(const Duration(milliseconds: 300), _saveDraft);
  }

  Future<void> _saveDraft() {
    final key = _draftKey;
    if (key == null) return Future.value();
    final value =
        draft.text.isEmpty &&
            pendingSignals.isEmpty &&
            inheritedRefs.isEmpty &&
            pendingImageBytes == null &&
            editingMessage == null &&
            _failedDraft == null
        ? null
        : jsonEncode({
            ..._draftSnapshot(),
            'before_edit': _beforeEdit,
            'failed': _failedDraft,
          });
    _draftWrites = _draftWrites
        .then((_) => storage.writeDraft(key, value))
        .catchError((Object e) {
          if (!_disposed) {
            notice = '草稿暂时无法保存到本机，请保留当前页面';
            changed();
          }
        });
    return _draftWrites;
  }

  Future<void> _restoreDraft() async {
    if (_draftRestored || _draftKey == null) return;
    _draftRestored = true;
    try {
      final raw = await storage.readDraft(_draftKey!);
      if (raw == null || _disposed || draft.text.isNotEmpty) return;
      final value = jsonDecode(raw) as Map<String, dynamic>;
      _beforeEdit = value['before_edit'] as Map<String, dynamic>?;
      _failedDraft = value['failed'] as Map<String, dynamic>?;
      if (_failedDraft != null) error = '上次回复未完成，可以重试';
      _applyDraft(value);
    } catch (_) {
      notice = '上次的草稿未能恢复，可以重新输入';
    }
  }

  Future<void> clearDraft() async {
    pendingSignals.clear();
    inheritedRefs.clear();
    _draftTimer?.cancel();
    draft.clear();
    editingMessage = null;
    _beforeEdit = null;
    _failedDraft = null;
    pendingImageBytes = null;
    pendingImageMime = null;
    await _saveDraft();
  }

  final draft = TextEditingController();
  final scroll = ScrollController();
  final inputFocus = FocusNode();
  final _picker = ImagePicker();
  String? pendingText;
  List<AgentAction> actions = [];
  AgentBriefing? briefing;
  List<TaskRun> desktopTasks = [];
  // 首页卡片只关心「电脑上正在发生的事」：查询即过滤未结束任务，
  // 已完成的报告去任务工作台看，别在首屏堆历史。
  String get desktopTasksQuery => '/bridge/tasks?state=active&limit=5';
  String? desktopReportDraft;
  bool _loadingDesktop = false;

  Future<void> refreshDesktopTasks() async {
    if (_loadingDesktop || _disposed) return;
    _loadingDesktop = true;
    try {
      final rows = (await api.list(desktopTasksQuery))
          .map((v) => TaskRun.fromJson(v as Map<String, dynamic>))
          .toList();
      if (!_disposed) {
        desktopTasks = rows;
        changed();
      }
    } catch (_) {
      /* 保留已加载任务，工作台可重试。 */
    } finally {
      _loadingDesktop = false;
    }
  }

  Initiative? initiative;
  // 从通知栏点开时对应的那一条问询：只影响主页先问哪一个，不绕过任何确认。
  String? focusedInquiryId;
  String? inquiryError;
  String? inquiryInProgress;
  // 通知栏能不能真的送达：null = 这个平台没有系统通道，不提示。
  bool? notificationsDeliverable;
  String? actionInProgress;
  Future<void> Function(Map<String, dynamic> result)? onClientAction;

  Future<void> refreshActions() async {
    try {
      desktopTasks = (await api.list(desktopTasksQuery))
          .map((v) => TaskRun.fromJson(v as Map<String, dynamic>))
          .toList();
    } catch (_) {
      /* 旧服务不影响聊天；工作台保留上次数据。 */
    }
    try {
      final pending = (await api.list('/agent/actions'))
          .map((v) => AgentAction.fromJson(v as Map<String, dynamic>))
          .toList();
      actions = [
        ...actions.where(
          (a) => a.status != 'pending' && !pending.any((p) => p.id == a.id),
        ),
        ...pending,
      ];
      actionsError = null;
    } catch (_) {
      actionsError = '操作卡暂时未能加载，请重试';
    }
    try {
      final value = await api.request('/agent/briefing');
      briefing = value is Map<String, dynamic>
          ? AgentBriefing.fromJson(value)
          : null;
    } catch (_) {
      // Chat remains available with an older server or a failed refresh.
    }
    try {
      final value = await api.request('/agent/initiative');
      initiative = value is Map<String, dynamic>
          ? Initiative.fromJson(value)
          : null;
      _syncReminders();
    } catch (_) {
      // 主动问询加载失败时保留上一次的内容，主页不至于突然空掉。
    }
    changed();
  }

  /// 通知投递走系统通道，只是应用外的入口：既不阻塞主页，也不把它的失败算进聊天。
  void _syncReminders() {
    unawaited(() async {
      final deliverable = await proactive.applyInitiative(initiative);
      if (deliverable != null &&
          deliverable != notificationsDeliverable &&
          !_disposed) {
        notificationsDeliverable = deliverable;
        changed();
      }
    }());
  }

  /// 取回"由通知栏点开"的那条问询；同样不阻塞首屏。
  void _takeNotificationFocus() {
    unawaited(() async {
      final id = await proactive.takePendingInquiry();
      if (id != null && !_disposed) {
        focusedInquiryId = id;
        changed();
      }
    }());
  }

  /// 只重取主动交互那一包：回答/先不用之后槽位状态变了，通知时刻也可能变了。
  Future<void> _reloadInitiative() async {
    try {
      final value = await api.request('/agent/initiative');
      if (value is Map<String, dynamic>) {
        initiative = Initiative.fromJson(value);
        _syncReminders();
      }
    } catch (_) {}
  }

  Future<void> answerInquiry(
    AgentInquiry item, {
    String? text,
    String? option,
    int? rating,
  }) async {
    if (inquiryInProgress != null) return;
    inquiryInProgress = item.id;
    inquiryError = null;
    changed();
    try {
      await api.object(
        '/agent/inquiries/${item.id}/answer',
        method: 'POST',
        body: {'text': ?text, 'option': ?option, 'rating': ?rating},
      );
      focusedInquiryId = null;
      await _reloadInitiative();
    } catch (e) {
      inquiryError = e.toString();
    } finally {
      inquiryInProgress = null;
      changed();
    }
  }

  Future<void> dismissInquiry(AgentInquiry item) async {
    if (inquiryInProgress != null) return;
    inquiryInProgress = item.id;
    inquiryError = null;
    changed();
    try {
      await api.request('/agent/inquiries/${item.id}/dismiss', method: 'POST');
      focusedInquiryId = null;
      await _reloadInitiative();
    } catch (e) {
      inquiryError = e.toString();
    } finally {
      inquiryInProgress = null;
      changed();
    }
  }

  Future<void> confirmAction(AgentAction action) async {
    if (actionInProgress != null) return;
    actionInProgress = action.id;
    error = null;
    changed();
    try {
      final saved = AgentAction.fromJson(
        await api.object(
          '/agent/actions/${action.id}/confirm',
          method: 'POST',
          body: {'version': action.version},
        ),
      );
      actions = [
        for (final a in actions)
          if (a.id == action.id) saved else a,
      ];
      final result = saved.result;
      if (action.tool == 'desktop_assign' && result?['id'] is String) {
        panelOpen = false;
        notice = null;
        changed();
        await refreshDesktopTasks();
        scrollToLatest();
        return;
      }
      if (result != null && onClientAction != null) {
        await onClientAction!(result);
      }
    } catch (e) {
      error = e.toString();
    } finally {
      actionInProgress = null;
      changed();
    }
  }

  Future<void> dismissAction(AgentAction action, {bool later = false}) async {
    try {
      await api.request(
        '/agent/actions/${action.id}/feedback',
        method: 'POST',
        body: {'action': later ? 'later' : 'dismiss'},
      );
      actions = [
        for (final a in actions)
          if (a.id == action.id)
            AgentAction.fromJson({
              ...a.toJson(),
              'status': later ? 'deferred' : 'dismissed',
            })
          else
            a,
      ];
    } catch (e) {
      error = e.toString();
    }
    changed();
  }

  final continuedDesktopActions = <String>{};
  void continueAfterDispatch(AgentAction action) {
    continuedDesktopActions.add(action.id);
    notice = null;
    inputFocus.requestFocus();
    changed();
  }

  Future<void> dismissBriefing() async {
    final item = briefing;
    if (item == null) return;
    try {
      await api.request(
        '/agent/briefing/${item.kind}/${item.id}/dismiss',
        method: 'POST',
      );
      briefing = null;
    } catch (e) {
      error = e.toString();
    }
    changed();
  }

  Future<void> openBriefing(ValueChanged<int> navigate) async {
    final item = briefing;
    if (item?.kind == 'recommendation' && onClientAction != null) {
      await onClientAction!({
        'client_action': 'open_page',
        'page': 'planning',
        'view': 'discover',
        'template_id': item!.id,
      });
      return;
    }
    if (item?.page == 'journal' && onClientAction != null) {
      await onClientAction!({
        'client_action': 'open_page',
        'page': 'journal',
        'day': item!.day,
        'view': item.report_type == 'natural_week' ? 'week' : 'day',
      });
    } else {
      navigate(1);
    }
  }

  // 流式回复进行中的累计文本（null = 没有流式气泡）。
  String? streamText;
  String? _activeRequestId;

  /// 中断当前生成：通知服务端停止（幂等），服务端会发 stopped 事件并关流。
  Future<void> stopGeneration() async {
    final requestId = _activeRequestId;
    if (requestId == null) return;
    try {
      await api.request(
        '/agent/stop',
        method: 'POST',
        body: {'request_id': requestId},
      );
    } catch (_) {}
    changed();
  }

  /// 先取回原文；发送前不改服务器消息，也不取消原来的卡片。
  Future<void> editMessage(Message message) async {
    if (busy || loading) return;
    error = null;
    try {
      final image = message.attachment_id == null
          ? null
          : await imageBytes(message.attachment_id!);
      if (message.attachment_id != null && image == null) {
        throw const ApiException('图片暂时无法加载，请稍后再编辑');
      }
      if (_disposed) return;
      _beforeEdit ??= _draftSnapshot();
      editingMessage = message;
      inheritedRefs = message.context_refs;
      pendingSignals.clear();
      pendingImageBytes = image;
      pendingImageMime = pendingImageBytes == null
          ? null
          : imageMimeCache[message.attachment_id] ?? 'image/jpeg';
      draft.text = ['（发送了一张图片）', '（发送了样例记录）'].contains(message.content)
          ? ''
          : message.content;
      draft.selection = TextSelection.collapsed(offset: draft.text.length);
      inputFocus.requestFocus();
      _scheduleDraftSave();
      changed();
    } catch (e) {
      error = e.toString();
      changed();
    }
  }

  void cancelEditing() {
    editingMessage = null;
    final previous = _beforeEdit;
    _beforeEdit = null;
    if (previous != null) _applyDraft(previous);
    changed();
    _scheduleDraftSave();
  }

  Message? sourceFor(Message message) {
    if (message.role == 'user') return message;
    if (message.parent_message_id != null) {
      for (final item in messages) {
        if (item.id == message.parent_message_id) return item;
      }
      return null;
    }
    return messages
        .where((m) => m.role == 'user' && m.sequence < message.sequence)
        .lastOrNull;
  }

  Future<void> regenerate(Message message) async {
    final source = sourceFor(message);
    if (source == null || busy) return;
    final previous = _draftSnapshot();
    await editMessage(source);
    if (error != null) return;
    final outgoing = _draftSnapshot();
    final hasReply = messages.any(
      (m) => m.role == 'assistant' && sourceFor(m)?.id == source.id,
    );
    await send(
      existingRequestId: hasReply ? null : source.request_id,
      existingRevisionId: source.revision_of,
    );
    if (draft.text.isEmpty ||
        (error != null && draft.text == outgoing['text'])) {
      _beforeEdit = null;
      _applyDraft(previous);
    }
  }

  Future<void> retryFailed() async {
    final failed = _failedDraft;
    if (failed == null) return load();
    final previous = _draftSnapshot();
    final failedSnapshot = {
      for (final key in [
        'text',
        'editing',
        'image',
        'mime',
        'signals',
        'context_refs',
      ])
        key: failed[key],
    };
    final preserve = jsonEncode(previous) != jsonEncode(failedSnapshot);
    _applyDraft(failed);
    await send(
      existingRequestId: failed['retry_id'] as String?,
      existingRevisionId: failed['retry_revision'] as String?,
    );
    if (preserve &&
        (draft.text.isEmpty ||
            (error != null && draft.text == failed['text']))) {
      _applyDraft(previous);
    }
  }

  Future<void> deleteTurn(Message message) async {
    final source = sourceFor(message);
    if (source == null || busy) return;
    try {
      await api.request('/agent/messages/${source.id}', method: 'DELETE');
      actions.removeWhere((a) => a.source_message_id == source.id);
      if (editingMessage?.id == source.id) cancelEditing();
      await load();
    } catch (e) {
      error = e.toString();
      changed();
    }
  }

  List<AgentAction> cardsFor(Message message) {
    final source = sourceFor(message);
    if (source == null) return [];
    final reply = messages
        .where((m) => m.role == 'assistant' && sourceFor(m)?.id == source.id)
        .lastOrNull;
    if ((reply?.id ?? source.id) != message.id) return [];
    return actions.where((a) => a.source_message_id == source.id).toList();
  }

  // 待发送图片（发送前预览）；attachmentId -> 已取回的字节缓存。
  Uint8List? pendingImageBytes;
  String? pendingImageMime;
  // 发送期间持有的图片字节：等待回复的气泡里继续显示这张图。
  Uint8List? pendingSentImage;
  final Map<String, Uint8List> imageCache = {};
  final Map<String, String> imageMimeCache = {};
  String? _pendingImageMime;

  void suggest(String text) {
    draft.text = text;
    draft.selection = TextSelection.collapsed(offset: text.length);
    inputFocus.requestFocus();
  }

  Future<void> pickImage(ImageSource source) async {
    if (busy || loading) return;
    try {
      final file = await _picker.pickImage(
        source: source,
        maxWidth: 1600,
        imageQuality: 72,
      );
      if (file == null || _disposed) return;
      pendingImageBytes = await file.readAsBytes();
      pendingImageMime = file.mimeType ?? 'image/jpeg';
      if (draft.text.trim().isEmpty) inputFocus.requestFocus();
      _scheduleDraftSave();
      changed();
    } catch (e) {
      error = e.toString();
      changed();
    }
  }

  void clearPendingImage() {
    pendingImageBytes = null;
    pendingImageMime = null;
    _scheduleDraftSave();
    changed();
  }

  /// 气泡里的图片：优先用本地缓存，否则按需回读（回读后入缓存）。
  Future<Uint8List?> imageBytes(String attachmentId) async {
    final cached = imageCache[attachmentId];
    if (cached != null) return cached;
    try {
      final data = await api.object('/agent/images/$attachmentId');
      final bytes = base64Decode((data['data_base64'] ?? '') as String);
      imageMimeCache[attachmentId] = data['mime_type'] as String;
      imageCache[attachmentId] = bytes;
      return bytes;
    } catch (_) {
      return null;
    }
  }

  void scrollToLatest() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_disposed && scroll.hasClients) {
        scroll.animateTo(
          scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOutCubic,
        );
      }
    });
  }

  List<Message> messages = [];
  bool busy = false, loading = true, loadingMore = false, hasMore = false;

  /// 本轮聚焦：发出新消息后收起更早的历史，只显示本轮对话；可一键展开回看。
  bool historyCollapsed = false;
  int? _turnStartSequence; // 本轮开始前的最大 sequence，本轮消息都比它大

  /// 当前应渲染的消息：聚焦模式只给本轮，展开模式给全部已加载记录。
  List<Message> get visibleMessages => historyCollapsed
      ? messages
            .where(
              (m) =>
                  _turnStartSequence == null ||
                  m.sequence > _turnStartSequence!,
            )
            .toList()
      : messages;

  /// 聚焦模式下是否还有本轮之外的记录可展开。
  bool get canExpandHistory =>
      historyCollapsed && (visibleMessages.length < messages.length || hasMore);

  void showHistory() {
    historyCollapsed = false;
    changed();
    scrollToLatest();
  }

  // 模型分层由服务端逐消息自动路由（无感知）；前端不展示、不干预。

  /// 面板/聊天双形态。刚进入应用（冷启动与 Web 刷新）始终是欢迎面板：历史信息
  /// 不该占住首屏。之后的下拉刷新保持当前形态，「开始新一轮」切回面板，发出消息进入聊天。
  bool panelOpen = true;
  bool _roundRequested = false;
  bool _started = false;

  /// 当前是否展示欢迎面板形态（首屏没有聊天记录时也按面板渲染）。
  bool get showsPanel => panelOpen || (messages.isEmpty && !busy);

  /// 面板态不渲染聊天消息，待确认的卡片必须出现在面板里，
  /// 否则用户只看到一句提示，却找不到那张卡。
  List<AgentAction> get panelCards =>
      actions.where((a) => a.status == 'pending').toList();
  bool _disposed = false;
  int? _oldestSequence;
  String? error, _requestId, _requestText;
  void changed() {
    if (!_disposed) notifyListeners();
  }

  static const _pageSize = 20;

  void _updateCursor(int fetched) {
    _oldestSequence = messages.isEmpty ? null : messages.first.sequence;
    hasMore = fetched >= _pageSize;
  }

  Future<void> load() async {
    if (busy || loadingMore) return;
    loading = true;
    error = null;
    changed();
    try {
      await _restoreDraft();
      _takeNotificationFocus();
      final rows = (await api.list('/agent/messages?limit=$_pageSize'))
          .map((v) => Message.fromJson(v as Map<String, dynamic>))
          .toList();
      messages = rows;
      actions = rows.expand((m) => m.actions).toList();
      _updateCursor(rows.length);
      panelOpen = !_started || messages.isEmpty || _roundRequested;
      _started = true;
      await refreshActions();
    } catch (e) {
      error = e.toString();
    } finally {
      loading = false;
      changed();
      // 面板从顶部开始：滚到底部会把待确认的卡片推出首屏。
      if (showsPanel) {
        if (scroll.hasClients) scroll.jumpTo(0);
      } else if (messages.isNotEmpty || error != null) {
        scrollToLatest();
      }
    }
  }

  /// 向上加载更早的消息（游标分页，服务端始终只有一个会话）。

  /// 打开新一轮面板；从聊天切回时滚到底部，方便继续查看记录。
  void openPanel() {
    _roundRequested = true;
    panelOpen = true;
    changed();
  }

  void closePanel() {
    _roundRequested = false;
    panelOpen = false;
    changed();
    if (messages.isNotEmpty) scrollToLatest();
  }

  /// 主动建议接入同一个聊天输入框，保留用户已经写下的草稿，由用户发送。
  void discussInitiative(String context) {
    if (draft.text.trim().isEmpty) {
      draft.text = context;
      draft.selection = TextSelection.collapsed(offset: draft.text.length);
    }
    inputFocus.requestFocus();
    changed();
  }

  void discussDesktopReport(String text) {
    if (draft.text.trim().isEmpty) {
      discussInitiative(text);
    } else {
      desktopReportDraft = text;
      changed();
    }
  }

  void appendDesktopReport() {
    final report = desktopReportDraft;
    if (report == null) return;
    final text = '${draft.text}\n\n$report';
    if (text.length > 4000) {
      notice = '草稿加报告超过输入上限，请先处理当前草稿。报告仍保留在任务工作台。';
      changed();
      return;
    }
    draft.text = text;
    draft.selection = TextSelection.collapsed(offset: text.length);
    desktopReportDraft = null;
    inputFocus.requestFocus();
    changed();
  }

  Future<void> loadMore() async {
    if (busy || loading || loadingMore || !hasMore || messages.isEmpty) return;
    loadingMore = true;
    changed();
    try {
      final rows = (await api.list(
        '/agent/messages?limit=$_pageSize&before=$_oldestSequence',
      )).map((v) => Message.fromJson(v as Map<String, dynamic>)).toList();
      if (rows.length < _pageSize) hasMore = false;
      messages = [...rows, ...messages];
      final oldIds = actions.map((a) => a.id).toSet();
      actions = [
        ...rows.expand((m) => m.actions).where((a) => !oldIds.contains(a.id)),
        ...actions,
      ];
      _updateCursor(rows.length);
    } catch (e) {
      error = e.toString();
    } finally {
      loadingMore = false;
      changed();
    }
  }

  Future<void> send({
    String? existingRequestId,
    String? existingRevisionId,
  }) async {
    final text = draft.text.trim();
    if (busy ||
        loading ||
        (text.isEmpty &&
            pendingImageBytes == null &&
            pendingSignals.isEmpty &&
            inheritedRefs.isEmpty)) {
      return;
    }
    final outgoingSignals = List<ExternalSignal>.of(pendingSignals);
    final outgoingInheritedRefs = List<ContextRef>.of(inheritedRefs);
    final outgoingRefs = [
      ...outgoingInheritedRefs,
      ...outgoingSignals.map((s) => ContextRef(id: s.id, kind: s.kind)),
    ];
    _inFlightRefs = outgoingRefs;
    final editing = editingMessage;
    final revisionId = existingRequestId == null
        ? editing?.id
        : existingRevisionId;
    final imageBytes = pendingImageBytes;
    final imageMime = pendingImageMime;
    final signature = jsonEncode([
      text,
      imageBytes == null ? null : base64Encode(imageBytes),
      revisionId,
      outgoingRefs.map((r) => r.toJson()).toList(),
    ]);
    if (signature != _requestText) {
      _requestText = signature;
      _requestId = const Uuid().v4();
    }
    if (existingRequestId != null) _requestId = existingRequestId;
    final requestId = _requestId!;
    _activeRequestId = requestId;
    _pendingMessageId = null;
    _stopped = false;
    notice = null;
    busy = true;
    pendingText = text;
    replyReceived = false;
    _failedDraft = {
      'signals': outgoingSignals.map((s) => s.toJson()).toList(),
      'context_refs': outgoingInheritedRefs.map((r) => r.toJson()).toList(),
      'text': text,
      'editing': editing?.toJson(),
      'image': imageBytes == null ? null : base64Encode(imageBytes),
      'mime': imageMime,
      'retry_id': requestId,
      'retry_revision': revisionId,
    };
    draft.clear();
    pendingSignals.clear();
    inheritedRefs.clear();
    editingMessage = null;
    streamText = null;
    error = null;
    panelOpen = false; // 一发出就进入聊天视图，能看到流式回复
    _roundRequested = false;
    _turnStartSequence = messages.isEmpty ? null : messages.last.sequence;
    // 发出新对话就把更早的历史收起，首屏只留本轮；点「查看更早的聊天」再展开。
    // 编辑重发和重新生成不折：那种情况下要改的正是本轮之前的旧消息，
    // 按 sequence 折起来等于把用户正在操作的那条藏掉。
    historyCollapsed = editing == null && _turnStartSequence != null;
    changed();
    scrollToLatest();
    // 等待回复期间气泡里继续显示这张图，响应回来后由 finally 清空。
    pendingSentImage = imageBytes;
    _pendingImageMime = imageMime;
    clearPendingImage();
    try {
      await _sendStreaming(text, requestId, imageBytes, imageMime, revisionId);
      await refreshActions();
      if (_disposed) return;
      if (_stopped) notice = '已停止生成，可重新生成回复';
      editingMessage = null;
      _beforeEdit = null;
      _failedDraft = null;
      _requestId = null;
      _requestText = null;
      _scheduleDraftSave();
      scrollToLatest();
    } catch (e) {
      error = e.toString();
      _failedDraft = {
        'signals': outgoingSignals.map((s) => s.toJson()).toList(),
        'context_refs': outgoingInheritedRefs.map((r) => r.toJson()).toList(),
        'text': text,
        'editing': editing?.toJson(),
        'image': imageBytes == null ? null : base64Encode(imageBytes),
        'mime': imageMime,
        'retry_id': requestId,
        'retry_revision': revisionId,
      };
      if (draft.text.isEmpty &&
          pendingImageBytes == null &&
          pendingSignals.isEmpty &&
          inheritedRefs.isEmpty) {
        draft.text = text;
        editingMessage = editing;
        pendingImageBytes = imageBytes;
        pendingImageMime = imageMime;
        pendingSignals = outgoingSignals;
        inheritedRefs = outgoingInheritedRefs;
      }
      _scheduleDraftSave();
    } finally {
      busy = false;
      pendingText = null;
      streamText = null;
      pendingSentImage = null;
      _activeRequestId = null;
      _pendingMessageId = null;
      changed();
      scrollToLatest();
    }
  }

  /// 流式发送：逐事件更新；零事件（传输层不支持或服务端旧版本）回退一次性请求。
  Future<void> _sendStreaming(
    String text,
    String requestId,
    Uint8List? imageBytes,
    String? imageMime,
    String? revisesMessageId,
  ) async {
    var events = 0;
    var terminal = false;
    try {
      await for (final ev in api.streamEvents(
        '/agent/stream',
        body: {
          'content': text,
          'request_id': requestId,
          'context_refs': _inFlightRefs.map((r) => r.toJson()).toList(),
          'revises_message_id': ?revisesMessageId,
          if (imageBytes != null && imageMime != null)
            'image': {
              'mime_type': imageMime,
              'data_base64': base64Encode(imageBytes),
            },
        },
      )) {
        events++;
        final data = ev.data;
        switch (ev.event) {
          case 'meta':
            _pendingMessageId =
                (data['user'] as Map<String, dynamic>)['id'] as String;
            _mergeMessages([
              Message.fromJson(data['user'] as Map<String, dynamic>),
            ]);
          case 'delta':
            streamText = (streamText ?? '') + ((data['text'] ?? '') as String);
            changed();
            scrollToLatest();
          case 'done':
            terminal = true;
            replyReceived = true;
            _mergeMessages([
              Message.fromJson(data['message'] as Map<String, dynamic>),
            ]);
          case 'error':
            throw ApiException((data['message'] ?? '生成失败') as String);
          case 'stopped':
            terminal = true;
            _stopped = true;
        }
      }
    } on UnsupportedError {
      if (events != 0) rethrow;
    }
    if (events == 0) {
      await _sendOnce(text, requestId, imageBytes, imageMime, revisesMessageId);
    } else if (!terminal) {
      throw const ApiException('回复连接已中断，请重试');
    }
  }

  void _mergeMessages(List<Message> received) {
    // 本会话刚发送的图片直接进缓存，气泡无需回读。
    final imageBytes = pendingSentImage;
    for (final m in received) {
      if (m.revision_of != null) {
        actions = [
          for (final a in actions)
            if (a.source_message_id == m.revision_of && a.status == 'pending')
              AgentAction.fromJson({...a.toJson(), 'status': 'dismissed'})
            else
              a,
        ];
      }
      if (m.attachment_id != null &&
          imageBytes != null &&
          !imageCache.containsKey(m.attachment_id)) {
        imageCache[m.attachment_id!] = imageBytes;
        if (_pendingImageMime != null) {
          imageMimeCache[m.attachment_id!] = _pendingImageMime!;
        }
      }
    }
    messages = [
      ...messages.where((m) => !received.any((r) => r.id == m.id)),
      ...received,
    ]..sort((a, b) => a.sequence.compareTo(b.sequence));
    changed();
  }

  /// 一次性请求兜底（与旧版服务端兼容；大模型回合超时 120s）。
  Future<void> _sendOnce(
    String text,
    String requestId,
    Uint8List? imageBytes,
    String? imageMime,
    String? revisesMessageId,
  ) async {
    final result = await api.request(
      '/agent/messages',
      method: 'POST',
      body: {
        'content': text,
        'request_id': requestId,
        'context_refs': _inFlightRefs.map((r) => r.toJson()).toList(),
        'revises_message_id': ?revisesMessageId,
        if (imageBytes != null && imageMime != null)
          'image': {
            'mime_type': imageMime,
            'data_base64': base64Encode(imageBytes),
          },
      },
      timeout: const Duration(seconds: 120),
    );
    if (_disposed) return;
    final received = (result as List)
        .map((v) => Message.fromJson(v as Map<String, dynamic>))
        .toList();
    replyReceived = true;
    _mergeMessages(received);
    scrollToLatest();
  }

  @override
  void dispose() {
    _draftTimer?.cancel();
    if (_draftRestored) unawaited(_saveDraft());
    _disposed = true;
    inputFocus.dispose();
    draft.dispose();
    scroll.dispose();
    super.dispose();
  }
}
