import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oneuleun/data.dart';
import 'package:oneuleun/experiment_tracking.dart';
import 'package:oneuleun/main.dart';

void main() {
  testWidgets('가게 탐색과 장바구니 동작을 이벤트로 남긴다', (tester) async {
    final events = <(String, Map<String, Object?>)>[];
    ExperimentTracking.debugSink = (name, detail) => events.add((name, detail));
    addTearDown(() => ExperimentTracking.debugSink = null);
    await tester.runAsync(() async {
      await tester.pumpWidget(const OneuleunApp());
      await tester.widget<FutureBuilder<Catalog>>(find.byType(FutureBuilder<Catalog>)).future;
    });
    await tester.pumpAndSettle();
    await tester.tap(find.text('GTS 버거 대전 관평점'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('담기').first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('장바구니 확인하기'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('수량 늘리기'));
    await tester.pumpAndSettle();
    expect(events.map((e) => e.$1), containsAllInOrder(['store_opened', 'cart_add_clicked', 'cart_added', 'cart_opened', 'cart_quantity_changed']));
    final added = events.firstWhere((e) => e.$1 == 'cart_added').$2;
    expect(added['store'], 'GTS 버거 대전 관평점');
    expect(added['menu'], isNotEmpty);
    expect(added['quantity'], 1);
    expect(events.last.$2['quantity'], 2);
  });
}
