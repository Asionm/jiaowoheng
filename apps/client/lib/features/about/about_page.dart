import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'about_api.dart';
import 'current_version.dart';
import 'updater.dart';

/// 「我的 → 设置」里的「关于交我衡」：整屏打开。
/// 顶部是品牌卡（Logo、名称、版本），下面是「应用信息」与版权信息。
Future<void> openAboutPage(BuildContext context, ApiClient api) =>
    Navigator.of(context)
        .push<void>(MaterialPageRoute(builder: (_) => AboutPage(api: api)));

/// 宽屏下内容不铺满整行：620px 是一屏读得舒服的宽度。
const double _contentWidth = 620;

class AboutPage extends StatefulWidget {
  const AboutPage({required this.api, super.key});
  final ApiClient api;
  @override
  State<AboutPage> createState() => _AboutPageState();
}

class _AboutPageState extends State<AboutPage> {
  late final AboutApi _api = AboutApi(widget.api);
  AboutAppInfo? _info;
  CurrentVersion? _current;
  String? _error;
  bool _checking = false, _updating = false, _checked = false;
  bool _updateAvailable = false;

  @override
  void initState() {
    super.initState();
    _reload();
  }

  Future<void> _reload() async {
    setState(() {
      _error = null;
    });
    try {
      final info = await _api.info();
      if (mounted) setState(() => _info = info);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
    final current = await loadCurrentVersion();
    if (mounted) {
      setState(() {
        _current = current;
      });
    }
  }

  bool get _hasUpdate {
    final info = _info;
    final current = _current;
    if (info == null || current == null || current.version.isEmpty) {
      return false;
    }
    return compareVersions(current.version, info.latest_version) < 0;
  }

  String get _versionLabel {
    final current = _current;
    if (current == null || current.version.isEmpty) return '未知';
    return current.build == null
        ? current.version
        : '${current.version} (${current.build})';
  }

  /// 「检查更新」行：没查过就现查；查过且有新版本时，这一行就是更新入口。
  Future<void> _onCheckUpdateTap() async {
    if (_checking || _updating) return;
    if (_checked && _updateAvailable) {
      await _updateNow();
      return;
    }
    setState(() {
      _checking = true;
      _error = null;
    });
    try {
      final info = await _api.info();
      if (!mounted) return;
      setState(() {
        _info = info;
        _checked = true;
        _updateAvailable = _hasUpdate;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Future<void> _updateNow() async {
    final info = _info;
    if (info == null || _updating) return;
    setState(() {
      _updating = true;
      _error = null;
    });
    try {
      await installUpdate(_api.resolveDownload(info.download_url));
      if (mounted && !kIsWeb) {
        notify(context, '下载完成，请在弹出的安装页确认安装');
      }
    } catch (e) {
      if (mounted) setState(() => _error = '更新未完成：$e');
    } finally {
      if (mounted) setState(() => _updating = false);
    }
  }

  String? get _checkStatusLabel {
    if (_checking) return '正在检查…';
    if (!_checked) return null;
    if (_updateAvailable) {
      return '新版本 ${_info?.latest_version ?? ''}';
    }
    return '已是最新';
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('关于交我衡'),
        backgroundColor: canvas,
        scrolledUnderElevation: 0,
        titleTextStyle: const TextStyle(
          fontSize: 17,
          fontWeight: FontWeight.w600,
          color: ink,
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 40),
        children: [
          Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: _contentWidth),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_error != null) ErrorNotice(_error!, retry: _reload),
                  _buildHeader(),
                  const SizedBox(height: 26),
                  const _SectionLabel('应用信息'),
                  const SizedBox(height: 10),
                  Surface(
                    padding: EdgeInsets.zero,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        _InfoRow(
                          icon: Icons.menu_book_outlined,
                          title: '功能介绍',
                          subtitle: '交我衡能帮你做什么',
                          onTap: () => _openFeatureIntro(context),
                        ),
                        const _RowDivider(indent: 70),
                        _buildUpdateCell(),
                        if (_updating) const _RowDivider(indent: 70),
                        if (_updating) _buildProgress(),
                      ],
                    ),
                  ),
                  const SizedBox(height: 26),
                  const _SectionLabel('关于'),
                  const SizedBox(height: 10),
                  const Surface(
                    child: Text(
                      '交我衡把健康、计划与每日回顾放在一起，再交给 Agent 串成一条生活线。'
                      '它不会替你擅自写入：候选建议先给你看，你确认之后才落到记录里。',
                      style: TextStyle(
                        fontSize: 12.5,
                        height: 1.75,
                        color: muted,
                      ),
                    ),
                  ),
                  const SizedBox(height: 30),
                  _buildFooter(),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// 品牌卡：白底 Logo 方块、应用名、一句话定位与版本徽章。
  Widget _buildHeader() => ClipRRect(
    borderRadius: BorderRadius.circular(24),
    child: DecoratedBox(
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xff2f6752), Color(0xff17392f)],
        ),
      ),
      child: Stack(
        children: [
          // 左上到右下的极淡高光：让深色卡有体积感，又不出现奇怪形状。
          Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [
                    Colors.white.withValues(alpha: .07),
                    Colors.transparent,
                  ],
                  stops: const [0, .62],
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(24, 26, 24, 22),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Container(
                      width: 60,
                      height: 60,
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(18),
                        boxShadow: [
                          BoxShadow(
                            color: Colors.black.withValues(alpha: .18),
                            blurRadius: 18,
                            offset: const Offset(0, 6),
                          ),
                        ],
                      ),
                      child: const BrandLogo(size: 44),
                    ),
                    const SizedBox(width: 16),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            _info?.app_name ?? '交我衡',
                            style: const TextStyle(
                              fontSize: 22,
                              height: 1.2,
                              letterSpacing: .4,
                              fontWeight: FontWeight.w700,
                              color: Colors.white,
                            ),
                          ),
                          const SizedBox(height: 7),
                          const Text(
                            '记录、计划与生活的 AI 伙伴',
                            style: TextStyle(
                              fontSize: 12.5,
                              height: 1.4,
                              color: Color(0xccf2f7f3),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 22),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    _VersionPill(text: '版本 $_versionLabel'),
                    if (_hasUpdate)
                      const _VersionPill(text: '有新版本可更新', accent: true),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );

  Widget _buildFooter() => const Text(
    '© 2026 交我衡 · 保留所有权利',
    textAlign: TextAlign.center,
    style: TextStyle(fontSize: 11, color: sage, height: 1.5),
  );

  Widget _buildUpdateCell() {
    final label = _checkStatusLabel;
    final available = _checked && _updateAvailable;
    return _InfoRow(
      icon: Icons.system_update_alt_rounded,
      title: '检查更新',
      subtitle: '获取最新版本',
      onTap: _onCheckUpdateTap,
      trailing: _checking
          ? const SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : label == null
          ? null
          : Text(
              label,
              style: TextStyle(
                fontSize: 12.5,
                height: 1.3,
                color: available ? forest : muted,
                fontWeight: available ? FontWeight.w700 : FontWeight.w500,
              ),
            ),
    );
  }

  Widget _buildProgress() => Padding(
    padding: const EdgeInsets.fromLTRB(70, 4, 16, 16),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const LinearProgressIndicator(minHeight: 3),
        const SizedBox(height: 8),
        Text(
          kIsWeb ? '正在刷新页面资源…' : '正在下载更新…',
          style: const TextStyle(fontSize: 12, color: muted),
        ),
      ],
    ),
  );

  void _openFeatureIntro(BuildContext context) {
    Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => FeatureIntroPage(info: _info)),
    );
  }
}

/// 「功能介绍」详情页：功能条目点开才显示对应内容，更新日志也在其中。
class FeatureIntroPage extends StatefulWidget {
  const FeatureIntroPage({required this.info, super.key});
  final AboutAppInfo? info;

  @override
  State<FeatureIntroPage> createState() => _FeatureIntroPageState();
}

class _FeatureIntroPageState extends State<FeatureIntroPage> {
  final Set<String> _expanded = {};

  void _toggle(String key) => setState(
    () => _expanded.contains(key) ? _expanded.remove(key) : _expanded.add(key),
  );

  @override
  Widget build(BuildContext context) {
    final info = widget.info;
    final features = info?.features ?? const <AboutFeatureItem>[];
    final changelog = info?.changelog ?? const <AboutChangelogItem>[];
    return Scaffold(
      appBar: AppBar(
        title: const Text('功能介绍'),
        backgroundColor: canvas,
        scrolledUnderElevation: 0,
        titleTextStyle: const TextStyle(
          fontSize: 17,
          fontWeight: FontWeight.w600,
          color: ink,
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 40),
        children: [
          Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: _contentWidth),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const _IntroNote('点开任意一项，可以看它具体做什么、数据怎么使用。'),
                  const SizedBox(height: 22),
                  const _SectionLabel('功能列表'),
                  const SizedBox(height: 10),
                  Surface(
                    padding: EdgeInsets.zero,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (features.isEmpty)
                          const Padding(
                            padding: EdgeInsets.symmetric(
                              horizontal: 16,
                              vertical: 20,
                            ),
                            child: Text(
                              '暂时没有可显示的功能条目',
                              style: TextStyle(fontSize: 12.5, color: muted),
                            ),
                          ),
                        for (var i = 0; i < features.length; i++) ...[
                          if (i > 0) const _RowDivider(indent: 60),
                          _FeatureRow(
                            index: i + 1,
                            title: features[i].title,
                            description: features[i].description,
                            open: _expanded.contains(features[i].title),
                            onToggle: () => _toggle(features[i].title),
                          ),
                        ],
                      ],
                    ),
                  ),
                  const SizedBox(height: 22),
                  const _SectionLabel('发布'),
                  const SizedBox(height: 10),
                  Surface(
                    padding: EdgeInsets.zero,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        _DisclosureHeader(
                          icon: Icons.history,
                          title: '更新日志',
                          open: _expanded.contains('更新日志'),
                          onToggle: () => _toggle('更新日志'),
                        ),
                        AnimatedSize(
                          duration: const Duration(milliseconds: 180),
                          curve: Curves.easeOutCubic,
                          alignment: Alignment.topCenter,
                          child: _expanded.contains('更新日志')
                              ? _buildChangelog(changelog)
                              : const SizedBox(width: double.infinity),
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
    );
  }

  Widget _buildChangelog(List<AboutChangelogItem> entries) {
    if (entries.isEmpty) {
      return const Padding(
        padding: EdgeInsets.fromLTRB(16, 0, 16, 16),
        child: Text('还没有发布记录', style: TextStyle(fontSize: 12.5, color: muted)),
      );
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (var i = 0; i < entries.length; i++)
            Container(
              width: double.infinity,
              margin: EdgeInsets.only(bottom: i == entries.length - 1 ? 0 : 10),
              padding: const EdgeInsets.fromLTRB(12, 10, 12, 11),
              decoration: BoxDecoration(
                color: const Color(0xfff6faf4),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: line),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'v${entries[i].version} · ${entries[i].released_at}',
                    style: const TextStyle(
                      fontSize: 12.5,
                      height: 1.3,
                      letterSpacing: .2,
                      fontWeight: FontWeight.w700,
                      color: forest,
                    ),
                  ),
                  const SizedBox(height: 6),
                  for (final note in entries[i].notes)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 2),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Padding(
                            padding: EdgeInsets.only(top: 7.5),
                            child: Icon(
                              Icons.fiber_manual_record,
                              size: 4,
                              color: sage,
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              note,
                              style: const TextStyle(
                                fontSize: 12.5,
                                color: muted,
                                height: 1.6,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// 小标签：分组标题，与页面其它地方的 kicker 同一语气。
class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(left: 4),
    child: Text(
      text,
      style: const TextStyle(
        fontSize: 12,
        letterSpacing: 1.2,
        fontWeight: FontWeight.w700,
        color: sage,
      ),
    ),
  );
}

/// 页面顶部的一句说明，不堆功能内容本身。
class _IntroNote extends StatelessWidget {
  const _IntroNote(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.fromLTRB(14, 13, 14, 13),
    decoration: BoxDecoration(
      color: mint,
      borderRadius: BorderRadius.circular(16),
      border: Border.all(color: line),
    ),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Padding(
          padding: EdgeInsets.only(top: 1),
          child: Icon(Icons.tips_and_updates_outlined, size: 17, color: forest),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            text,
            style: const TextStyle(fontSize: 12.5, height: 1.6, color: muted),
          ),
        ),
      ],
    ),
  );
}

class _VersionPill extends StatelessWidget {
  const _VersionPill({required this.text, this.accent = false});
  final String text;
  final bool accent;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 5),
    decoration: BoxDecoration(
      color: accent
          ? const Color(0x33f0b27a)
          : Colors.white.withValues(alpha: .13),
      borderRadius: BorderRadius.circular(100),
      border: Border.all(
        color: accent
            ? const Color(0x66f0b27a)
            : Colors.white.withValues(alpha: .16),
      ),
    ),
    child: Text(
      text,
      style: TextStyle(
        fontSize: 11.5,
        height: 1.2,
        letterSpacing: .2,
        fontWeight: FontWeight.w600,
        color: accent ? const Color(0xfff6c9a4) : const Color(0xe6ffffff),
      ),
    ),
  );
}

/// 卡片内的行分隔线：左侧让出图标块，右侧通到卡片边。
class _RowDivider extends StatelessWidget {
  const _RowDivider({required this.indent});
  final double indent;
  @override
  Widget build(BuildContext context) => Container(
    height: 1,
    color: line,
    margin: EdgeInsets.only(left: indent),
  );
}

/// 信息行：图标块 + 标题 + 一句说明，右侧可带状态文字。
class _InfoRow extends StatelessWidget {
  const _InfoRow({
    required this.icon,
    required this.title,
    required this.subtitle,
    this.trailing,
    this.onTap,
  });
  final IconData icon;
  final String title, subtitle;
  final Widget? trailing;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onTap,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(16, 14, 14, 14),
      child: Row(
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: mint,
              borderRadius: BorderRadius.circular(13),
            ),
            child: Icon(icon, size: 20, color: forest),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(
                    fontSize: 14.5,
                    height: 1.3,
                    fontWeight: FontWeight.w600,
                    color: ink,
                  ),
                ),
                const SizedBox(height: 3),
                Text(
                  subtitle,
                  style: const TextStyle(
                    fontSize: 12,
                    height: 1.4,
                    color: muted,
                  ),
                ),
              ],
            ),
          ),
          if (trailing != null) ...[const SizedBox(width: 10), trailing!],
          const SizedBox(width: 4),
          const Icon(Icons.chevron_right, size: 18, color: sage),
        ],
      ),
    ),
  );
}

/// 可展开的一行：编号 + 标题，展开后是正文说明。
class _FeatureRow extends StatelessWidget {
  const _FeatureRow({
    required this.index,
    required this.title,
    required this.description,
    required this.open,
    required this.onToggle,
  });
  final int index;
  final String title, description;
  final bool open;
  final VoidCallback onToggle;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      InkWell(
        onTap: onToggle,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 13, 14, 13),
          child: Row(
            children: [
              Container(
                width: 28,
                height: 28,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: open ? forest : mint,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  index.toString().padLeft(2, '0'),
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    letterSpacing: .3,
                    color: open ? Colors.white : forest,
                  ),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  title,
                  style: const TextStyle(
                    fontSize: 14.5,
                    height: 1.3,
                    fontWeight: FontWeight.w600,
                    color: ink,
                  ),
                ),
              ),
              AnimatedRotation(
                turns: open ? 0.5 : 0,
                duration: const Duration(milliseconds: 160),
                child: const Icon(Icons.expand_more, size: 20, color: sage),
              ),
            ],
          ),
        ),
      ),
      AnimatedSize(
        duration: const Duration(milliseconds: 180),
        curve: Curves.easeOutCubic,
        alignment: Alignment.topCenter,
        child: open
            ? Padding(
                padding: const EdgeInsets.fromLTRB(56, 0, 20, 16),
                child: Text(
                  description,
                  style: const TextStyle(
                    fontSize: 13,
                    height: 1.7,
                    color: muted,
                  ),
                ),
              )
            : const SizedBox(width: double.infinity),
      ),
    ],
  );
}

/// 与功能行同构的展开头，用于「更新日志」。
class _DisclosureHeader extends StatelessWidget {
  const _DisclosureHeader({
    required this.icon,
    required this.title,
    required this.open,
    required this.onToggle,
  });
  final IconData icon;
  final String title;
  final bool open;
  final VoidCallback onToggle;

  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onToggle,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(16, 13, 14, 13),
      child: Row(
        children: [
          Container(
            width: 28,
            height: 28,
            decoration: BoxDecoration(
              color: open ? forest : mint,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(icon, size: 16, color: open ? Colors.white : forest),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              title,
              style: const TextStyle(
                fontSize: 14.5,
                height: 1.3,
                fontWeight: FontWeight.w600,
                color: ink,
              ),
            ),
          ),
          AnimatedRotation(
            turns: open ? 0.5 : 0,
            duration: const Duration(milliseconds: 160),
            child: const Icon(Icons.expand_more, size: 20, color: sage),
          ),
        ],
      ),
    ),
  );
}
