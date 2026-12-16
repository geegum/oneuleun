import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oneuleun/recommendation_loading.dart';

void main() {
  testWidgets('대기 화면은 요청을 보여주고 오래 걸리면 안내를 바꾼다', (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(body: RecommendationLoading(request: '따뜻하고 맵지 않은 음식')),
    ));

    expect(find.text('오늘의 메뉴를\n찾고 있어요'), findsOneWidget);
    expect(find.text('따뜻하고 맵지 않은 음식'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.text('메뉴를 찾는 데 잠시 시간이 걸릴 수 있어요.'), findsOneWidget);

    await tester.pump(const Duration(seconds: 25));
    expect(find.text('아직 메뉴를 찾고 있어요. 조금만 더 기다려 주세요.'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('좁은 화면과 큰 글씨에서도 요청을 표시한다', (tester) async {
    tester.view.physicalSize = const Size(320, 568);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(textScaler: const TextScaler.linear(1.5)),
        child: child!,
      ),
      home: const Scaffold(body: RecommendationLoading(request: '가벼운 점심')),
    ));
    expect(find.text('가벼운 점심'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

}
