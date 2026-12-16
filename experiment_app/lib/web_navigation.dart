import 'dart:js_interop';

@JS('location.assign')
external void _navigate(String url);

void openAiPage() => _navigate('/ai/');
