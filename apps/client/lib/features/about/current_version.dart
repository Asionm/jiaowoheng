/// 本地当前版本的只读描述；取不到时页面如实显示「未知」，不编造。
class CurrentVersion {
  const CurrentVersion({required this.version, this.build});
  final String version;
  final int? build;
}

/// 语义化比较 x.y.z 版本号；解析不了的段按 0 处理，忽略前缀与 build 号。
int compareVersions(String a, String b) {
  List<int> parts(String v) =>
      v.split('.').map((part) => int.tryParse(part.trim()) ?? 0).toList();
  final left = parts(a);
  final right = parts(b);
  final length = left.length > right.length ? left.length : right.length;
  for (var i = 0; i < length; i++) {
    final l = i < left.length ? left[i] : 0;
    final r = i < right.length ? right[i] : 0;
    if (l != r) return l.compareTo(r);
  }
  return 0;
}
