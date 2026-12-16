import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:oneuleun/conversation.dart';
import 'package:oneuleun/recommendation.dart';

void main() {
  testWidgets('조건만 선택해 대화 없이 바로 추천한다', (tester) async {
    RecommendationInput? selected;
    List<Map<String, String>>? sent;
    await tester.pumpWidget(MaterialApp(home: ConversationPage(
      categories: const ['한식', '피자'], categoryIcon: (_) => const Icon(Icons.restaurant),
      onRecommend: (input, messages, cutoffs) async {
        selected = input;
        sent = messages;
        return const ConversationRecommendations([], '결과 없음');
      },
    )));
    await tester.tap(find.text('혼밥'));
    await tester.pumpAndSettle();
    expect(tester.widget<FilterChip>(find.widgetWithText(FilterChip, '혼밥')).selected, isTrue);
    await tester.tap(find.text('혼밥'));
    await tester.pumpAndSettle();
    expect(tester.widget<FilterChip>(find.widgetWithText(FilterChip, '혼밥')).selected, isFalse);
    await tester.tap(find.text('혼밥'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('1만원 이하'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('한식'));
    await tester.tap(find.text('피자'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('메뉴 추천받기'));
    await tester.pumpAndSettle();
    expect(selected!.partySize, '혼밥');
    expect(selected!.budget, '1만원 이하');
    expect(selected!.categories, containsAll(['한식', '피자']));
    expect(sent, isEmpty);
    expect(find.text('조건에 맞는 메뉴를 찾지 못했어요.'), findsOneWidget);
  });

  testWidgets('답변을 기다리는 중에도 작성 중인 내용을 추천에 반영한다', (tester) async {
    final pending = Completer<http.Response>();
    List<Map<String, String>>? sent;
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(home: ConversationPage(
        categories: const [], categoryIcon: (_) => const Icon(Icons.restaurant),
        onRecommend: (input, messages, cutoffs) async {
          sent = messages;
          return const ConversationRecommendations([], null);
        },
      )));
      await tester.enterText(find.byType(TextField), '따뜻한 음식');
      await tester.tap(find.byTooltip('메시지 보내기'));
      await tester.pump();
      expect(find.text('답변을 생각하고 있어요'), findsOneWidget);
      await tester.enterText(find.byType(TextField), '맵지 않게');
      await tester.tap(find.text('메뉴 추천받기'));
      await tester.pumpAndSettle();
      expect(sent, [
        {'role': 'user', 'content': '따뜻한 음식'},
        {'role': 'user', 'content': '맵지 않게'},
      ]);
      pending.complete(http.Response('{"reply":"어떤 음식이 좋으세요?"}', 200));
      await tester.pump();
      expect(find.text('어떤 음식이 좋으세요?'), findsNothing);
      expect(tester.takeException(), isNull);
    }, () => MockClient((_) => pending.future));
  });

  testWidgets('Enter는 전송하고 Shift+Enter는 전송하지 않는다', (tester) async {
    final pending = Completer<http.Response>();
    var requests = 0;
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(home: ConversationPage(
        categories: const [], categoryIcon: (_) => const Icon(Icons.restaurant),
        onRecommend: (input, messages, cutoffs) async => const ConversationRecommendations([], null),
      )));
      await tester.enterText(find.byType(TextField), '따뜻한 음식');
      await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
      await tester.pump();
      expect(requests, 0);
      expect(tester.widget<TextField>(find.byType(TextField)).controller!.text, '따뜻한 음식');
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pump();
      expect(requests, 1);
      expect(find.text('따뜻한 음식'), findsOneWidget);
      pending.complete(http.Response('{"reply":"좋아요"}', 200));
      await tester.pump();
    }, () => MockClient((_) { requests++; return pending.future; }));
  });

  testWidgets('한글 조합 중 Enter는 조합 완료 후 전송한다', (tester) async {
    var requests = 0;
    await http.runWithClient(() async {
      await tester.pumpWidget(MaterialApp(home: ConversationPage(
        categories: const [], categoryIcon: (_) => const Icon(Icons.restaurant),
        onRecommend: (input, messages, cutoffs) async => const ConversationRecommendations([], null),
      )));
      await tester.tap(find.byType(TextField));
      tester.testTextInput.updateEditingValue(const TextEditingValue(
        text: '한', selection: TextSelection.collapsed(offset: 1), composing: TextRange(start: 0, end: 1)));
      await tester.pump();
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pump();
      expect(requests, 0);
      tester.testTextInput.updateEditingValue(const TextEditingValue(
        text: '한', selection: TextSelection.collapsed(offset: 1), composing: TextRange.empty));
      await tester.pump();
      await tester.pump();
      expect(requests, 1);
    }, () => MockClient((_) async { requests++; return http.Response('{"reply":"네"}', 200); }));
  });
}
