part of 'agent.dart';

/// 服务端还没有 /agent/initiative 时的旧首屏：问候或已有的一条主动提示。
class _LegacyHeroCard extends StatelessWidget {
  const _LegacyHeroCard({
    required this.controller,
    required this.greeting,
    required this.navigate,
  });
  final AgentController controller;
  final String greeting;
  final ValueChanged<int> navigate;

  @override
  Widget build(BuildContext context) {
    final item = controller.briefing;
    return Surface(
      color: forest,
      gradient: const LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [Color(0xff2b604e), Color(0xff1a4035)],
      ),
      padding: const EdgeInsets.all(22),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(
                Icons.auto_awesome,
                color: Color(0xffcae2d0),
                size: 20,
              ),
              const SizedBox(width: 8),
              Text(
                item == null ? '留一点时间，给自己' : '交我衡 · 顺手看一眼',
                style: const TextStyle(color: Color(0xffcae2d0), fontSize: 13),
              ),
            ],
          ),
          const SizedBox(height: 16),
          Text(
            item?.title ?? '$greeting。\n想聊点什么？',
            style: const TextStyle(
              fontSize: 23,
              height: 1.5,
              color: Colors.white,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 10),
          Text(
            item?.body ?? '记下日常、理清思路，或从一个小小的计划开始。',
            style: const TextStyle(color: Color(0xffcae2d0), height: 1.8),
          ),
          const SizedBox(height: 20),
          FilledButton.tonal(
            style: FilledButton.styleFrom(
              backgroundColor: mint,
              foregroundColor: forest,
            ),
            onPressed: item == null
                ? () => navigate(1)
                : () => controller.openBriefing(navigate),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(item == null ? '安排我的一天' : '去看看'),
                const SizedBox(width: 12),
                const Icon(Icons.arrow_forward, size: 18),
              ],
            ),
          ),
          if (item != null)
            TextButton(
              style: TextButton.styleFrom(
                foregroundColor: const Color(0xffcae2d0),
              ),
              onPressed: controller.dismissBriefing,
              child: const Text('先不用'),
            ),
        ],
      ),
    );
  }
}

/// 主页的主动区：智能体先交代自己看到的现状，再按用户自己的记录节奏问当下该问的那一句。
/// 卡片内容全部来自 /agent/initiative 的真实聚合与已授权事实，问题本身不写业务数据；
/// 只有用户明确回答，回答里的那一句才按各自的授权落到健康自报里。
class _InitiativeCard extends StatelessWidget {
  const _InitiativeCard({
    required this.controller,
    required this.data,
    required this.navigate,
    required this.active,
    required this.timezone,
  });
  final AgentController controller;
  final Initiative data;
  final ValueChanged<int> navigate;
  final bool active;
  final String timezone;

  static const _soft = muted;

  /// 通知栏点进来的那一条优先；否则问已到点、还没回答的那一条。
  /// 服务端只把待答问题放进 question，这里再挡一次，避免已回答的条目被当成新问题。
  AgentInquiry? get _current {
    final focused = controller.focusedInquiryId;
    if (focused != null) {
      for (final item in data.plan) {
        if (item.id == focused && item.status == 'pending') return item;
      }
    }
    final question = data.question;
    return question != null && question.status == 'pending' ? question : null;
  }

  @override
  Widget build(BuildContext context) {
    final question = _current;
    final deadlines = data.notices.where((n) => n.kind == 'deadline').toList();
    final primary = deadlines.firstOrNull;
    final cards = <CardStackEntry>[
      if (primary != null)
        CardStackEntry('notice', (_) => _hero(primary))
      else if (controller.briefing != null)
        CardStackEntry('notice', (_) => Surface(child: _briefing())),
      if (question != null)
        CardStackEntry(
          'question',
          (_) => Surface(
            padding: const EdgeInsets.all(20),
            child: _question(question),
          ),
        ),
      if (deadlines.length > 1)
        CardStackEntry(
          'reminders',
          (_) => _notices(deadlines.skip(1).toList()),
        ),
      if (primary == null && controller.briefing == null && question == null)
        CardStackEntry(
          'quiet',
          (_) => Surface(padding: const EdgeInsets.all(22), child: _silence()),
        ),
      CardStackEntry(
        'fragment',
        (front) => DemoLifeFragmentCard(
          accountKey: controller.userId ?? 'preview',
          timezone: timezone,
          active: active && front,
        ),
      ),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 6, bottom: 22),
          child: Text(
            data.state.text,
            style: const TextStyle(color: muted, fontSize: 13, height: 1.7),
          ),
        ),
        AppCardStack(
          key: const ValueKey('home-card-stack'),
          cards: cards,
          preferredId: controller.focusedInquiryId != null ? 'question' : null,
        ),
        for (final notice in data.notices.where((n) => n.kind == 'caring'))
          Padding(
            padding: const EdgeInsets.only(top: 18),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.spa_outlined, color: sage, size: 18),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    notice.text,
                    style: const TextStyle(
                      color: muted,
                      fontSize: 13,
                      height: 1.7,
                    ),
                  ),
                ),
              ],
            ),
          ),
        _notificationHint(),
        const SizedBox(height: 12),
      ],
    );
  }

  Widget _hero(InitiativeNotice notice) => Surface(
    onTap: () => navigate(1),
    color: forest,
    gradient: const LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: [Color(0xff2b604e), Color(0xff1a4035)],
    ),
    padding: const EdgeInsets.all(24),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Row(
          children: [
            Icon(Icons.auto_awesome, size: 18, color: Color(0xffcae2d0)),
            SizedBox(width: 8),
            Text(
              '交我衡 · 为你留意',
              style: TextStyle(color: Color(0xffcae2d0), fontSize: 12),
            ),
          ],
        ),
        const SizedBox(height: 18),
        Text(
          notice.text,
          style: const TextStyle(
            color: Colors.white,
            fontSize: 24,
            height: 1.4,
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 10),
        InkWell(
          onTap: () => navigate(1),
          child: Text(
            '先理清下一步，再决定怎么安排。',
            style: const TextStyle(
              color: Color(0xffd5e6da),
              fontSize: 15,
              height: 1.8,
            ),
          ),
        ),
        const SizedBox(height: 22),
        Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            FilledButton.tonal(
              style: FilledButton.styleFrom(
                backgroundColor: mint,
                foregroundColor: forest,
              ),
              onPressed: () => controller.discussInitiative(
                '${notice.text} 帮我梳理一个可执行的下一步，调整计划前先让我确认。',
              ),
              child: const Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text('一起理一下'),
                  SizedBox(width: 14),
                  Icon(Icons.north_east, size: 16),
                ],
              ),
            ),
            TextButton(
              style: TextButton.styleFrom(
                foregroundColor: const Color(0xffd5e6da),
              ),
              onPressed: () => navigate(1),
              child: const Text('查看计划'),
            ),
          ],
        ),
      ],
    ),
  );

  /// 建议提醒与主动关心：到期/逾期/提前几天由服务端按事实写好，这里只负责显示与跳转。
  Widget _notices(List<InitiativeNotice> notices) => Surface(
    padding: const EdgeInsets.all(20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          '也替你记着',
          style: TextStyle(
            fontSize: 13,
            color: muted,
            fontWeight: FontWeight.w600,
          ),
        ),
        const SizedBox(height: 10),
        for (var i = 0; i < notices.length; i++) ...[
          if (i > 0) const Divider(height: 24, color: line),
          InkWell(
            onTap: () => navigate(1),
            borderRadius: BorderRadius.circular(10),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: Row(
                children: [
                  const Icon(Icons.event_note_outlined, color: sage, size: 20),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      notices[i].text,
                      style: const TextStyle(
                        color: ink,
                        fontSize: 14,
                        height: 1.7,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  const Icon(Icons.chevron_right, color: sage, size: 18),
                ],
              ),
            ),
          ),
        ],
      ],
    ),
  );

  Widget _question(AgentInquiry item) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Row(
        children: [
          Icon(Icons.wb_sunny_outlined, size: 17, color: sage),
          SizedBox(width: 8),
          Text('也关心一下你', style: TextStyle(color: muted, fontSize: 12)),
        ],
      ),
      const SizedBox(height: 14),
      Text(
        item.question,
        style: const TextStyle(
          color: ink,
          fontSize: 19,
          height: 1.5,
          fontWeight: FontWeight.w700,
        ),
      ),
      if (item.evidence_note.isNotEmpty) ...[
        const SizedBox(height: 8),
        Text(
          item.evidence_note,
          style: const TextStyle(color: _soft, fontSize: 12, height: 1.6),
        ),
      ],
      const SizedBox(height: 14),
      _answerArea(item),
      if (item.prompt == 'rating') ...[
        const SizedBox(height: 6),
        const Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text('有些疲惫', style: TextStyle(color: muted, fontSize: 11)),
            Text('精力充沛', style: TextStyle(color: muted, fontSize: 11)),
          ],
        ),
      ],
      if (controller.inquiryError != null) ...[
        const SizedBox(height: 8),
        Text(
          controller.inquiryError!,
          style: const TextStyle(color: ink, fontSize: 12, height: 1.6),
        ),
      ],
      const SizedBox(height: 6),
      Row(
        children: [
          TextButton(
            style: TextButton.styleFrom(foregroundColor: _soft),
            onPressed: controller.inquiryInProgress == null
                ? () => controller.dismissInquiry(item)
                : null,
            child: const Text('先不用'),
          ),
          const Spacer(),
          TextButton(
            style: TextButton.styleFrom(foregroundColor: _soft),
            onPressed: () =>
                controller.discussInitiative('关于“${item.question}”，我想多说几句：'),
            child: const Text('想多说几句'),
          ),
        ],
      ),
    ],
  );

  /// 委派建议选「派给桌面 Agent」时顺手带到待办页：那台待办的编辑弹窗里
  /// 有「指派给桌面」，候选卡流程从那里继续；其余选项只记答案。
  Future<void> _answerChoice(AgentInquiry item, String option) async {
    await controller.answerInquiry(item, option: option);
    if (controller.inquiryError == null &&
        item.kind == 'delegation' &&
        option == '派给桌面 Agent') {
      navigate(1);
    }
  }

  Widget _answerArea(AgentInquiry item) {
    final busy = controller.inquiryInProgress == item.id;
    if (busy) {
      return const Row(
        children: [
          SizedBox(
            width: 16,
            height: 16,
            child: CircularProgressIndicator(strokeWidth: 2, color: ink),
          ),
          SizedBox(width: 10),
          Text('正在记下…', style: TextStyle(color: _soft, fontSize: 13)),
        ],
      );
    }
    if (item.prompt == 'choice') {
      return Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          for (final option in item.options)
            OutlinedButton(
              style: OutlinedButton.styleFrom(
                foregroundColor: forest,
                side: const BorderSide(color: _soft),
              ),
              onPressed: () => _answerChoice(item, option),
              child: Text(option),
            ),
          if (item.options.isEmpty)
            Text('这次没有可选项，选先不用就好。', style: const TextStyle(color: _soft)),
        ],
      );
    }
    if (item.prompt == 'rating') {
      return Row(
        children: [
          for (var value = 1; value <= 5; value++)
            Expanded(
              child: Padding(
                padding: EdgeInsets.only(right: value == 5 ? 0 : 6),
                child: OutlinedButton(
                  style: OutlinedButton.styleFrom(
                    foregroundColor: forest,
                    side: const BorderSide(color: _soft),
                    padding: EdgeInsets.zero,
                  ),
                  onPressed: () =>
                      controller.answerInquiry(item, rating: value),
                  child: Text('$value'),
                ),
              ),
            ),
        ],
      );
    }
    return _TextAnswer(
      key: ValueKey(item.id),
      onSubmit: (text) => controller.answerInquiry(item, text: text),
    );
  }

  /// 没到问的时候不解释机制、不报时刻：主动性要看不出来，也不需要用户按点等待。
  Widget _silence() => const Text(
    '这会儿没什么要问的，你先忙。',
    style: TextStyle(
      color: ink,
      fontSize: 17,
      height: 1.6,
      fontWeight: FontWeight.w600,
    ),
  );

  /// 通知权限没开时如实说一句：不假装系统会提醒，也不解释问询的时刻安排。
  Widget _notificationHint() {
    if (controller.notificationsDeliverable != false) {
      return const SizedBox.shrink();
    }
    if (!data.plan.any((item) => item.status == 'pending')) {
      return const SizedBox.shrink();
    }
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Row(
        children: [
          const Icon(Icons.notifications_off_outlined, color: _soft, size: 15),
          const SizedBox(width: 6),
          Expanded(
            child: Text(
              '系统通知没开权限，我只能在你回到应用时问一句。',
              style: const TextStyle(color: _soft, fontSize: 12, height: 1.5),
            ),
          ),
        ],
      ),
    );
  }

  Widget _briefing() {
    final item = controller.briefing;
    if (item == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.title,
                  style: const TextStyle(
                    color: ink,
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                Text(
                  item.body,
                  style: const TextStyle(
                    color: _soft,
                    fontSize: 12,
                    height: 1.5,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          TextButton(
            style: TextButton.styleFrom(foregroundColor: _soft),
            onPressed: controller.dismissBriefing,
            child: const Text('先不用'),
          ),
          TextButton(
            style: TextButton.styleFrom(foregroundColor: forest),
            onPressed: () => controller.openBriefing(navigate),
            child: const Text('去看看'),
          ),
        ],
      ),
    );
  }
}

/// 文本作答：一次一问，写完就提交，不攒成表单。
class _TextAnswer extends StatefulWidget {
  const _TextAnswer({required this.onSubmit, super.key});
  final ValueChanged<String> onSubmit;

  @override
  State<_TextAnswer> createState() => _TextAnswerState();
}

class _TextAnswerState extends State<_TextAnswer> {
  final _text = TextEditingController();

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.end,
    children: [
      Expanded(
        child: TextField(
          controller: _text,
          minLines: 1,
          maxLines: 3,
          maxLength: 500,
          style: const TextStyle(color: ink),
          decoration: InputDecoration(
            counterText: '',
            hintText: '一句话就好',
            hintStyle: const TextStyle(color: Color(0xff79a18a)),
            enabledBorder: const UnderlineInputBorder(
              borderSide: BorderSide(color: Color(0xffe4ece3)),
            ),
            focusedBorder: const UnderlineInputBorder(
              borderSide: BorderSide(color: Color(0xffcae2d0)),
            ),
          ),
          onSubmitted: (value) => _submit(value),
        ),
      ),
      const SizedBox(width: 8),
      FilledButton.tonal(
        style: FilledButton.styleFrom(
          backgroundColor: mint,
          foregroundColor: forest,
        ),
        onPressed: () => _submit(_text.text),
        child: const Text('记下'),
      ),
    ],
  );

  void _submit(String value) {
    final text = value.trim();
    if (text.isEmpty) return;
    _text.clear();
    widget.onSubmit(text);
  }
}
