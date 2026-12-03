import 'package:material_ui/material_ui.dart';

import '../../shared/ui/components.dart';
import '../distribution/public.dart';

const _orange = Color(0xffd28b58);
const _warm = Color(0xfffaf3e9);

class LandingPage extends StatefulWidget {
  const LandingPage({required this.onEnter, super.key});
  final ValueChanged<bool> onEnter;
  @override
  State<LandingPage> createState() => _LandingPageState();
}

class _LandingPageState extends State<LandingPage> {
  final _featuresKey = GlobalKey();
  final _downloadKey = GlobalKey();
  bool _busyApk = false, _busyBridge = false;
  void _reveal(GlobalKey key) {
    if (key.currentContext case final BuildContext context) {
      Scrollable.ensureVisible(
        context,
        duration: const Duration(milliseconds: 400),
        curve: Curves.easeOutCubic,
      );
    }
  }

  Future<void> _download({required bool apk}) async {
    setState(() {
      if (apk) {
        _busyApk = true;
      } else {
        _busyBridge = true;
      }
    });
    try {
      if (apk) {
        await downloadAndroid();
      } else {
        await downloadWindowsBridge();
      }
    } catch (_) {
      if (mounted) {
        notify(context, apk ? '安装包暂时无法下载，请稍后重试' : '连通器暂时无法下载，请稍后重试');
      }
    } finally {
      if (mounted) {
        setState(() {
          if (apk) {
            _busyApk = false;
          } else {
            _busyBridge = false;
          }
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: canvas,
    body: SafeArea(
      child: SingleChildScrollView(
        child: Column(
          children: [
            _content(_navigation()),
            _content(
              LayoutBuilder(
                builder: (context, box) => _hero(box.maxWidth >= 940),
              ),
            ),
            _content(
              Padding(
                key: _featuresKey,
                padding: const EdgeInsets.symmetric(vertical: 52),
                child: const _Features(),
              ),
            ),
            Container(
              width: double.infinity,
              color: const Color(0xffedf3ed),
              child: _content(
                Padding(
                  key: _downloadKey,
                  padding: const EdgeInsets.symmetric(vertical: 64),
                  child: _downloads(),
                ),
              ),
            ),
            _content(_footer()),
          ],
        ),
      ),
    ),
  );

  Widget _content(Widget child) => Center(
    child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 1320),
      child: Padding(
        padding: EdgeInsets.symmetric(
          horizontal: MediaQuery.sizeOf(context).width < 600 ? 22 : 48,
        ),
        child: child,
      ),
    ),
  );

  Widget _navigation() => LayoutBuilder(
    builder: (context, box) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 24),
      child: Row(
        children: [
          const BrandLogo(size: 34),
          const SizedBox(width: 10),
          Text(
            '交我衡',
            style: TextStyle(
              fontSize: box.maxWidth < 330 ? 18 : 21,
              fontWeight: FontWeight.w700,
              color: ink,
            ),
          ),
          const Spacer(),
          if (box.maxWidth >= 600) ...[
            TextButton(
              onPressed: () => _reveal(_featuresKey),
              child: const Text('三大特性'),
            ),
            const SizedBox(width: 14),
            TextButton(
              onPressed: () => _reveal(_downloadKey),
              child: const Text('客户端下载'),
            ),
            const SizedBox(width: 28),
          ] else if (box.maxWidth >= 330)
            IconButton(
              tooltip: '客户端下载',
              onPressed: () => _reveal(_downloadKey),
              icon: const Icon(Icons.download_outlined, size: 20),
            ),
          OutlinedButton(
            onPressed: () => widget.onEnter(false),
            style: OutlinedButton.styleFrom(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
            ),
            child: const Text('登录 / 注册'),
          ),
        ],
      ),
    ),
  );

  Widget _hero(bool wide) {
    final copy = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const _Eyebrow('以「衡」为核的生活智能体'),
        const SizedBox(height: 24),
        Text.rich(
          const TextSpan(
            children: [
              TextSpan(
                text: '让生活，\n',
                style: TextStyle(color: ink),
              ),
              TextSpan(
                text: '找到自己的衡。',
                style: TextStyle(color: sage),
              ),
            ],
          ),
          style: TextStyle(
            fontSize: wide
                ? 55
                : MediaQuery.sizeOf(context).width < 380
                ? 34
                : 39,
            fontWeight: FontWeight.w700,
            height: 1.35,
            letterSpacing: -1.3,
          ),
        ),
        const SizedBox(height: 24),
        const Text(
          '衡量事情的轻重，也照看人的状态。',
          style: TextStyle(fontSize: 17, color: forest, height: 1.7),
        ),
        const SizedBox(height: 10),
        const Text(
          '该提醒时主动，能代劳时接力。\n在计划、健康与行动之间，找到恰好的分寸。',
          style: TextStyle(fontSize: 14, color: muted, height: 1.95),
        ),
        const SizedBox(height: 32),
        Wrap(
          spacing: 14,
          runSpacing: 12,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            FilledButton(
              onPressed: () => widget.onEnter(true),
              style: FilledButton.styleFrom(
                padding: const EdgeInsets.symmetric(
                  horizontal: 24,
                  vertical: 19,
                ),
              ),
              child: const Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text('开启我的日常'),
                  SizedBox(width: 18),
                  Icon(Icons.north_east, size: 17),
                ],
              ),
            ),
            TextButton(
              onPressed: () => _reveal(_featuresKey),
              child: const Text('认识交我衡 ↓'),
            ),
          ],
        ),
        const SizedBox(height: 30),
        const Text(
          '无感  ·  主动  ·  一键',
          style: TextStyle(color: muted, fontSize: 12, letterSpacing: .6),
        ),
      ],
    );
    return Padding(
      padding: EdgeInsets.only(top: wide ? 48 : 28, bottom: wide ? 44 : 12),
      child: wide
          ? Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                Expanded(flex: 10, child: copy),
                const SizedBox(width: 40),
                const Expanded(flex: 11, child: _ProductScene()),
              ],
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                copy,
                const SizedBox(height: 40),
                const _ProductScene(),
              ],
            ),
    );
  }

  Widget _downloads() => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const _Eyebrow('WHEREVER YOUR DAY TAKES YOU'),
      const SizedBox(height: 16),
      const Text(
        '随身记录，电脑接力。',
        style: TextStyle(
          color: ink,
          fontSize: 32,
          fontWeight: FontWeight.w700,
          height: 1.4,
        ),
      ),
      const SizedBox(height: 12),
      const Text(
        '在不同设备之间，延续同一件事。',
        style: TextStyle(color: muted, fontSize: 14, height: 1.8),
      ),
      const SizedBox(height: 30),
      LayoutBuilder(
        builder: (context, box) {
          final wide = box.maxWidth >= 760;
          final cards = [
            _DownloadCard(
              icon: Icons.android_outlined,
              title: 'Android 应用',
              tag: '随手记下每一天',
              description: '记录计划与健康，接收提醒，也能随时查看电脑上的任务进展。',
              label: _busyApk ? '正在准备下载…' : '下载 APK',
              onTap: _busyApk ? null : () => _download(apk: true),
            ),
            _DownloadCard(
              icon: Icons.desktop_windows_outlined,
              title: 'Windows 连通器',
              tag: '让想法在电脑上落地',
              description: '双击 EXE 打开桌面助手。登录同一账号，连接电脑上的 Agent，接收任务并回传进度与结果。',
              label: _busyBridge ? '正在准备下载…' : '下载 Windows EXE',
              onTap: _busyBridge ? null : () => _download(apk: false),
            ),
          ];
          // 自然高度：滚动容器没有有限高度，不能在这里用纵向 stretch。
          return wide
              ? Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: cards[0]),
                    const SizedBox(width: 20),
                    Expanded(child: cards[1]),
                  ],
                )
              : Column(
                  children: [cards[0], const SizedBox(height: 16), cards[1]],
                );
        },
      ),
    ],
  );

  Widget _footer() => Padding(
    padding: const EdgeInsets.symmetric(vertical: 32),
    child: Wrap(
      alignment: WrapAlignment.spaceBetween,
      spacing: 30,
      runSpacing: 12,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            BrandLogo(size: 24),
            SizedBox(width: 10),
            Text(
              '交我衡',
              style: TextStyle(color: forest, fontWeight: FontWeight.w700),
            ),
          ],
        ),
        const Text(
          '知轻重，有分寸，能行动。',
          style: TextStyle(color: muted, fontSize: 12),
        ),
        TextButton(
          onPressed: () => widget.onEnter(false),
          child: const Text('进入交我衡 ↗'),
        ),
      ],
    ),
  );
}

class _Eyebrow extends StatelessWidget {
  const _Eyebrow(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Text(
    text,
    style: const TextStyle(
      fontSize: 10,
      color: sage,
      letterSpacing: 2,
      fontWeight: FontWeight.w700,
    ),
  );
}

class _Features extends StatelessWidget {
  const _Features();
  static const cards = [
    _FeatureCard(
      number: '01',
      title: '无感',
      subtitle: '理解你。',
      icon: Icons.spa_outlined,
      description: '不用事事交代，也能慢慢懂你的习惯与目标。',
      color: _warm,
    ),
    _FeatureCard(
      number: '02',
      title: '主动',
      subtitle: '关心你。',
      icon: Icons.auto_awesome_outlined,
      description: '不等你开口，主动发现你的需求与困扰。',
      color: mint,
    ),
    _FeatureCard(
      number: '03',
      title: '一键',
      subtitle: '帮助你。',
      icon: Icons.touch_app_outlined,
      description: '不止提供建议，更能帮你把想法变成行动。',
      color: Color(0xffeef1f6),
    ),
  ];
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Divider(color: line, height: 1),
      const SizedBox(height: 45),
      const _Eyebrow('THE ART OF BALANCE'),
      const SizedBox(height: 14),
      const Text(
        '从「衡」出发，\n让智能体懂得分寸。',
        style: TextStyle(
          fontSize: 30,
          color: ink,
          height: 1.4,
          fontWeight: FontWeight.w700,
        ),
      ),
      const SizedBox(height: 14),
      const SizedBox(
        width: 720,
        child: Text(
          '事情有轻重，生活有张弛。交我衡连接计划、健康与桌面执行，把提醒、记录和行动放进同一段日常里。',
          style: TextStyle(fontSize: 14, color: muted, height: 1.9),
        ),
      ),
      const SizedBox(height: 30),
      LayoutBuilder(
        builder: (context, box) {
          if (box.maxWidth >= 850) {
            return Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (var i = 0; i < cards.length; i++) ...[
                  if (i > 0) const SizedBox(width: 20),
                  Expanded(child: cards[i]),
                ],
              ],
            );
          }
          return Column(
            children: [
              for (var i = 0; i < cards.length; i++) ...[
                if (i > 0) const SizedBox(height: 16),
                cards[i],
              ],
            ],
          );
        },
      ),
    ],
  );
}

class _FeatureCard extends StatelessWidget {
  const _FeatureCard({
    required this.number,
    required this.title,
    required this.subtitle,
    required this.description,
    required this.icon,
    required this.color,
  });
  final String number, title, subtitle, description;
  final IconData icon;
  final Color color;
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(26),
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: BorderRadius.circular(22),
      border: Border.all(color: line),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: color,
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(icon, color: forest, size: 21),
            ),
            const Spacer(),
            Text(number, style: const TextStyle(color: sage, fontSize: 12)),
          ],
        ),
        const SizedBox(height: 26),
        Text(
          title,
          style: const TextStyle(
            color: ink,
            fontSize: 25,
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 10),
        Text(
          subtitle,
          style: const TextStyle(
            fontSize: 14,
            fontWeight: FontWeight.w600,
            color: forest,
          ),
        ),
        const SizedBox(height: 12),
        Text(
          description,
          style: const TextStyle(fontSize: 13, color: muted, height: 1.9),
        ),
      ],
    ),
  );
}

class _DownloadCard extends StatelessWidget {
  const _DownloadCard({
    required this.icon,
    required this.title,
    required this.tag,
    required this.description,
    required this.label,
    required this.onTap,
  });
  final IconData icon;
  final String title, tag, description, label;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) => Surface(
    padding: const EdgeInsets.all(26),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(icon, size: 27, color: forest),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                title,
                style: const TextStyle(
                  color: ink,
                  fontSize: 20,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        Text(tag, style: const TextStyle(color: forest, fontSize: 13)),
        const SizedBox(height: 8),
        Text(
          description,
          style: const TextStyle(color: muted, fontSize: 13, height: 1.9),
        ),
        const SizedBox(height: 24),
        OutlinedButton.icon(
          onPressed: onTap,
          icon: const Icon(Icons.download_outlined, size: 17),
          label: Text(label),
        ),
      ],
    ),
  );
}

/// 登录前的产品交互示意，不读取或伪造账号中的真实记录。
class _ProductScene extends StatelessWidget {
  const _ProductScene();
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final roomy = box.maxWidth >= 460;
      return Container(
        key: const ValueKey('landing-product-scene'),
        padding: EdgeInsets.fromLTRB(roomy ? 24 : 12, 30, roomy ? 24 : 12, 24),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(30),
          gradient: const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xffe7efe5), Color(0xfff3eee3)],
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 0, 8, 16),
              child: Row(
                children: [
                  const Icon(Icons.blur_on, color: forest, size: 18),
                  const SizedBox(width: 7),
                  const Text(
                    '生活有回应，行动有着落。',
                    style: TextStyle(color: forest, fontSize: 12),
                  ),
                  const Spacer(),
                  if (roomy)
                    const Text(
                      '产品交互示意',
                      style: TextStyle(color: muted, fontSize: 10),
                    ),
                ],
              ),
            ),
            Container(
              decoration: BoxDecoration(
                color: canvas,
                borderRadius: BorderRadius.circular(18),
                border: Border.all(color: Colors.white, width: 3),
                boxShadow: [
                  BoxShadow(
                    color: forest.withValues(alpha: .09),
                    blurRadius: 30,
                    offset: const Offset(0, 12),
                  ),
                ],
              ),
              child: Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 16,
                      vertical: 12,
                    ),
                    child: Row(
                      children: [
                        for (final c in [
                          Color(0xffd6dfd4),
                          Color(0xffe7d9c6),
                          Color(0xffb3c8b5),
                        ])
                          Padding(
                            padding: const EdgeInsets.only(right: 5),
                            child: Container(
                              width: 6,
                              height: 6,
                              decoration: BoxDecoration(
                                color: c,
                                shape: BoxShape.circle,
                              ),
                            ),
                          ),
                        const Spacer(),
                        const Text(
                          '交我衡 · 你的日常',
                          style: TextStyle(color: muted, fontSize: 10),
                        ),
                      ],
                    ),
                  ),
                  const Divider(height: 1, color: line),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (roomy) const _PreviewRail(),
                      Expanded(
                        child: Padding(
                          padding: EdgeInsets.all(roomy ? 22 : 16),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text(
                                '今天，找到你的节奏。',
                                style: TextStyle(
                                  fontSize: 19,
                                  color: ink,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              const SizedBox(height: 6),
                              const Text(
                                '把精力留给真正想做的事。',
                                style: TextStyle(fontSize: 11, color: muted),
                              ),
                              const SizedBox(height: 18),
                              Container(
                                width: double.infinity,
                                padding: const EdgeInsets.all(18),
                                decoration: BoxDecoration(
                                  color: forest,
                                  borderRadius: BorderRadius.circular(15),
                                ),
                                child: const Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      children: [
                                        Icon(
                                          Icons.auto_awesome,
                                          size: 14,
                                          color: Color(0xffcce1ce),
                                        ),
                                        SizedBox(width: 6),
                                        Text(
                                          '为你留意',
                                          style: TextStyle(
                                            fontSize: 10,
                                            color: Color(0xffcce1ce),
                                          ),
                                        ),
                                      ],
                                    ),
                                    SizedBox(height: 12),
                                    Text(
                                      '先理轻重，再走一步。',
                                      style: TextStyle(
                                        fontSize: 18,
                                        color: Colors.white,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                    SizedBox(height: 8),
                                    Text(
                                      '报告今天到期。要不要先拆出一个小步骤？',
                                      style: TextStyle(
                                        fontSize: 11,
                                        color: Color(0xffd5e6d8),
                                        height: 1.8,
                                      ),
                                    ),
                                    SizedBox(height: 16),
                                    _PreviewAction(),
                                  ],
                                ),
                              ),
                              const SizedBox(height: 12),
                              const Row(
                                children: [
                                  Expanded(
                                    child: _PreviewTile(
                                      Icons.spa_outlined,
                                      '也关心一下你',
                                      '现在精力怎么样？',
                                      mint,
                                    ),
                                  ),
                                  SizedBox(width: 10),
                                  Expanded(
                                    child: _PreviewTile(
                                      Icons.desktop_windows_outlined,
                                      '电脑上的进展',
                                      '执行报告已回传',
                                      _warm,
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 18),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 10,
                                  vertical: 10,
                                ),
                                decoration: BoxDecoration(
                                  color: Colors.white,
                                  borderRadius: BorderRadius.circular(10),
                                  border: Border.all(color: line),
                                ),
                                child: const Row(
                                  children: [
                                    Icon(Icons.add, size: 15, color: sage),
                                    SizedBox(width: 8),
                                    Expanded(
                                      child: Text(
                                        '把想法说出来…',
                                        style: TextStyle(
                                          fontSize: 10,
                                          color: sage,
                                        ),
                                      ),
                                    ),
                                    Icon(
                                      Icons.arrow_upward,
                                      size: 14,
                                      color: forest,
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 20),
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 8),
              child: Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Icon(Icons.circle, color: _orange, size: 6),
                  Text('想法', style: TextStyle(color: muted, fontSize: 11)),
                  Icon(Icons.arrow_forward, size: 12, color: sage),
                  Text('安排', style: TextStyle(color: muted, fontSize: 11)),
                  Icon(Icons.arrow_forward, size: 12, color: sage),
                  Text('行动', style: TextStyle(color: forest, fontSize: 11)),
                  Text(
                    '  每一步，都由你掌握。',
                    style: TextStyle(color: muted, fontSize: 11),
                  ),
                ],
              ),
            ),
          ],
        ),
      );
    },
  );
}

class _PreviewRail extends StatelessWidget {
  const _PreviewRail();
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(13, 22, 0, 0),
    child: Column(
      children: [
        const BrandLogo(size: 25),
        const SizedBox(height: 22),
        for (final icon in [
          Icons.auto_awesome,
          Icons.event_note_outlined,
          Icons.favorite_outline,
          Icons.person_outline,
        ])
          Padding(
            padding: const EdgeInsets.only(bottom: 22),
            child: Icon(icon, size: 18, color: sage),
          ),
      ],
    ),
  );
}

class _PreviewAction extends StatelessWidget {
  const _PreviewAction();
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
    decoration: BoxDecoration(
      color: mint,
      borderRadius: BorderRadius.circular(8),
    ),
    child: const Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          '一起理一下',
          style: TextStyle(
            color: forest,
            fontSize: 10,
            fontWeight: FontWeight.w700,
          ),
        ),
        SizedBox(width: 16),
        Icon(Icons.north_east, color: forest, size: 12),
      ],
    ),
  );
}

class _PreviewTile extends StatelessWidget {
  const _PreviewTile(this.icon, this.label, this.text, this.color);
  final IconData icon;
  final String label, text;
  final Color color;
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: color,
      borderRadius: BorderRadius.circular(12),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 16, color: sage),
        const SizedBox(height: 8),
        Text(label, style: const TextStyle(color: muted, fontSize: 9)),
        const SizedBox(height: 5),
        Text(
          text,
          style: const TextStyle(
            color: forest,
            fontSize: 11,
            fontWeight: FontWeight.w600,
            height: 1.5,
          ),
        ),
      ],
    ),
  );
}
