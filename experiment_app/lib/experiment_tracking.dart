import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart' show kIsWeb, visibleForTesting;
import 'package:http/http.dart' as http;

class ExperimentTracking {
  @visibleForTesting
  static void Function(String, Map<String, Object?>)? debugSink;
  static String? _token;
  static Timer? _timer;
  static Future<void> _queue = Future.value();
  static int _refreshVersion = 0;

  static void start() {
    if (!kIsWeb || _timer != null) return;
    _refresh();
    _timer = Timer.periodic(const Duration(seconds: 1), (_) => _refresh());
  }

  static Future<void> _refresh() async {
    final version = ++_refreshVersion;
    try {
      final response = await http.get(Uri.base.resolve('/api/experiment/session'));
      if (version == _refreshVersion && response.statusCode == 200) _token = jsonDecode(response.body)['token'] as String?;
    } catch (_) { if (version == _refreshVersion) _token = null; }
  }

  static void event(String name, [Map<String, Object?> detail = const {}]) {
    debugSink?.call(name, detail);
    final token = _token;
    if (!kIsWeb || token == null) return;
    final body = jsonEncode({'token': token, 'event': name, 'detail': detail,
      'client_time': DateTime.now().toIso8601String()});
    _queue = _queue.then((_) async {
      try {
        await http.post(Uri.base.resolve('/api/experiment/event'),
            headers: {'Content-Type': 'application/json'}, body: body);
      } catch (_) { /* Tracking must not block the UI. */ }
    });
  }
}
