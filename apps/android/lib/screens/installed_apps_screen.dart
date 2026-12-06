import 'dart:async';
import 'package:material_ui/material_ui.dart';
import '../theme/mh_theme.dart';

class InstalledAppsScreen extends StatefulWidget {
  final String hostName;
  final bool isConnected;
  final Stream<List<Map<String, dynamic>>> appsStream;
  final ValueChanged<bool> onRefreshApps;
  final ValueChanged<String> onLaunchApp;

  const InstalledAppsScreen({
    super.key,
    required this.hostName,
    required this.isConnected,
    required this.appsStream,
    required this.onRefreshApps,
    required this.onLaunchApp,
  });

  @override
  State<InstalledAppsScreen> createState() => _InstalledAppsScreenState();
}

class _InstalledAppsScreenState extends State<InstalledAppsScreen> {
  final _searchCtrl = TextEditingController();
  List<Map<String, dynamic>> _apps = [];
  StreamSubscription? _sub;
  String _query = '';

  @override
  void initState() {
    super.initState();
    _sub = widget.appsStream.listen((list) {
      if (mounted) setState(() => _apps = list);
    });
    if (widget.isConnected) {
      widget.onRefreshApps(false);
    }
  }

  @override
  void dispose() {
    _sub?.cancel();
    _searchCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final filtered = _apps.where((a) {
      if (_query.isEmpty) return true;
      final name = (a['name'] as String? ?? '').toLowerCase();
      final pub = (a['publisher'] as String? ?? '').toLowerCase();
      return name.contains(_query) || pub.contains(_query);
    }).toList();

    return Scaffold(
      appBar: AppBar(
        title: Text('Apps • ${widget.hostName}'),
        actions: [
          IconButton(
            tooltip: 'Refresh applications',
            onPressed:
                widget.isConnected ? () => widget.onRefreshApps(true) : null,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 10),
            child: TextField(
              controller: _searchCtrl,
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.search),
                hintText: 'Search installed applications...',
              ),
              onChanged: (v) => setState(() => _query = v.trim().toLowerCase()),
            ),
          ),
          Expanded(
            child: !widget.isConnected
                ? const Center(
                    child: Text(
                      'Connect to this PC first to view & launch apps.',
                      style: TextStyle(color: MhTheme.mutedGrey),
                    ),
                  )
                : filtered.isEmpty
                    ? Center(
                        child: Text(
                          _apps.isEmpty
                              ? 'Loading installed apps from ${widget.hostName}...'
                              : 'No matching applications found.',
                          style: const TextStyle(color: MhTheme.mutedGrey),
                        ),
                      )
                    : ListView.builder(
                        padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
                        itemCount: filtered.length,
                        itemBuilder: (context, idx) {
                          final app = filtered[idx];
                          final name = (app['name'] as String?) ?? 'App';
                          final pub = (app['publisher'] as String?) ?? '';
                          final ver = (app['version'] as String?) ?? '';
                          final appId = (app['app_id'] as String?) ?? name;
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: MhSurfaceCard(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 14, vertical: 10),
                              child: Row(
                                children: [
                                  const Icon(Icons.apps_rounded,
                                      color: Colors.white),
                                  const SizedBox(width: 12),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          name,
                                          style: const TextStyle(
                                              fontWeight: FontWeight.w700),
                                        ),
                                        if (pub.isNotEmpty || ver.isNotEmpty)
                                          Text(
                                            [pub, ver]
                                                .where((s) => s.isNotEmpty)
                                                .join(' • '),
                                            style: const TextStyle(
                                              fontSize: 11,
                                              color: MhTheme.mutedGrey,
                                            ),
                                          ),
                                      ],
                                    ),
                                  ),
                                  FilledButton.tonal(
                                    onPressed: () {
                                      widget.onLaunchApp(appId);
                                      ScaffoldMessenger.of(context)
                                          .showSnackBar(
                                        SnackBar(
                                          content: Text(
                                              'Launching $name on ${widget.hostName}...'),
                                          duration: const Duration(seconds: 2),
                                        ),
                                      );
                                    },
                                    child: const Text('Open'),
                                  ),
                                ],
                              ),
                            ),
                          );
                        },
                      ),
          ),
        ],
      ),
    );
  }
}
