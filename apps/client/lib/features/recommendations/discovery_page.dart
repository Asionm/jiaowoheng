import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'discovery_view.dart';

class DiscoveryPage extends StatelessWidget {
  const DiscoveryPage({
    required this.api,
    this.templateId,
    this.onAdopted,
    super.key,
  });
  final ApiClient api;
  final String? templateId;
  final VoidCallback? onAdopted;
  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: canvas,
    appBar: AppBar(title: const Text('灵感')),
    body: SafeArea(
      top: false,
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 680),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
            child: DiscoveryView(
              api: api,
              templateId: templateId,
              onAdopted: onAdopted,
            ),
          ),
        ),
      ),
    ),
  );
}
