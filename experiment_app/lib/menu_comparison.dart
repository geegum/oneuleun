import 'package:flutter/material.dart';
import 'app_colors.dart';

import 'data.dart';

class MenuRecommendation {
  final Restaurant store;
  final MenuItem menu;
  final List<String> evidence;
  final List<String> unknown;
  final List<String> conflicted;
  final String? generalFoodInfo;
  final bool deliveryVerified;
  final bool ingredientRequested;
  final bool ingredientMatch;

  const MenuRecommendation(this.store, this.menu, {
    this.evidence = const [],
    this.unknown = const [],
    this.conflicted = const [],
    this.generalFoodInfo,
    this.deliveryVerified = false,
    this.ingredientRequested = false,
    this.ingredientMatch = false,
  });
}

List<MenuRecommendation> randomMenuRecommendations(Catalog catalog) {
  final available = [
    for (final store in catalog.restaurants.where((store) => store.canAdd))
      for (final menu in store.menus.where((menu) => menu.price != null))
        MenuRecommendation(store, menu),
  ]..shuffle();
  final byStore = <String, MenuRecommendation>{};
  for (final item in available) {
    byStore.putIfAbsent(item.store.id, () => item);
    if (byStore.length == 3) return byStore.values.toList();
  }
  return [
    ...byStore.values,
    ...available.where((item) => byStore[item.store.id] != item),
  ].take(3).toList();
}

class MenuComparisonAttribute {
  final String label;
  final IconData icon;
  final String Function(MenuRecommendation) value;

  const MenuComparisonAttribute(this.label, this.icon, this.value);
}

final defaultComparisonAttributes = [
  MenuComparisonAttribute('예상 합계', Icons.receipt_long_outlined, (item) {
    final fee = item.store.fee;
    final price = item.menu.price;
    return fee == null || price == null ? '—' : won(price + fee);
  }),
  MenuComparisonAttribute('메뉴 가격', Icons.payments_outlined,
      (item) => item.menu.price == null ? '—' : won(item.menu.price!)),
  MenuComparisonAttribute('예상 배달비', Icons.delivery_dining_outlined,
      (item) => item.store.fee == null ? '—' : won(item.store.fee!)),
  MenuComparisonAttribute(
      '가게까지 직선거리',
      Icons.near_me_outlined,
      (item) => item.store.distance == null
          ? '—'
          : distanceLabel(item.store.distance)),
  MenuComparisonAttribute(
      '가게 평균 별점',
      Icons.star_outline_rounded,
      (item) => item.store.averageRating == null
          ? '—'
          : '${item.store.averageRating!.toStringAsFixed(2)} / 5'),
  MenuComparisonAttribute(
      '메뉴 설명',
      Icons.notes_rounded,
      (item) => item.menu.description?.trim().isNotEmpty == true
          ? item.menu.description!
          : '—'),
  MenuComparisonAttribute('음식 정보', Icons.soup_kitchen_outlined, (item) {
    return item.generalFoodInfo ?? '정보 확인 중';
  }),
  MenuComparisonAttribute('리뷰 근거', Icons.rate_review_outlined, (item) {
    if (item.evidence.isEmpty) return '메뉴별 맛 정보 확인 중';
    return item.evidence.toSet().join('\n');
  }),
  MenuComparisonAttribute('조건 확인', Icons.fact_check_outlined, (item) {
    final notes = <String>[
      if (item.conflicted.isNotEmpty) '피하려는 맛이 언급됨: ${item.conflicted.join(', ')}',
      if (item.unknown.isNotEmpty) '맛 정보 확인 중: ${item.unknown.join(', ')}',
      if (item.ingredientRequested && !item.ingredientMatch) '요청한 재료 확인 중',
      if (!item.deliveryVerified) '배달 가능 여부 확인 중',
    ];
    return notes.isEmpty ? '—' : notes.join('\n');
  }),
];

class MenuComparison extends StatelessWidget {
  final List<MenuRecommendation> items;
  final List<MenuComparisonAttribute> attributes;
  final Widget Function(String category) categoryIcon;
  final ValueChanged<MenuRecommendation> onChoose;
  final String? message;

  const MenuComparison({
    super.key,
    required this.items,
    required this.attributes,
    required this.categoryIcon,
    required this.onChoose,
    this.message,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListView(
      key: const PageStorageKey('menu-comparison'),
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 32),
      children: [
        Text('어떤 메뉴가 당기나요?',
            textAlign: TextAlign.center,
            style: theme.textTheme.headlineSmall
                ?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 6),
        Text(message ?? (items.isEmpty ? '비교할 수 있는 메뉴가 없어요.' : '요청하신 조건과 메뉴 정보를 바탕으로 골랐어요.'),
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(color: AppColors.secondaryText)),
        if (items.isNotEmpty) ...[
          const SizedBox(height: 22),
          IntrinsicHeight(
              child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: columns((item) => menuHeader(context, item)),
          )),
          const SizedBox(height: 20),
          for (final attribute in attributes) ...[
            const Divider(height: 1),
            const SizedBox(height: 14),
            Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              Icon(attribute.icon, size: 18, color: theme.colorScheme.primary),
              const SizedBox(width: 6),
              Text(attribute.label, style: theme.textTheme.labelLarge),
            ]),
            const SizedBox(height: 10),
            Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: columns((item) => Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 4),
                      child: Text(attribute.value(item),
                          textAlign: TextAlign.center,
                          style: theme.textTheme.bodyMedium
                              ?.copyWith(height: 1.4)),
                    ))),
            const SizedBox(height: 16),
          ],
        ],
      ],
    );
  }

  List<Widget> columns(Widget Function(MenuRecommendation) buildCell) => [
        for (var index = 0; index < items.length; index++) ...[
          if (index > 0) const SizedBox(width: 8),
          Expanded(child: buildCell(items[index])),
        ],
      ];

  Widget menuHeader(BuildContext context, MenuRecommendation item) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.fromLTRB(6, 8, 6, 14),
      decoration: BoxDecoration(
          color: AppColors.card, borderRadius: BorderRadius.circular(18)),
      child: Column(children: [
        FilledButton(
          onPressed: () => onChoose(item),
          style: FilledButton.styleFrom(
              padding: const EdgeInsets.symmetric(horizontal: 8)),
          child: const Text('이 메뉴로', textAlign: TextAlign.center),
        ),
        const SizedBox(height: 8),
        categoryIcon(item.store.category),
        const SizedBox(height: 12),
        Text(item.menu.name,
            textAlign: TextAlign.center,
            style: theme.textTheme.titleSmall
                ?.copyWith(fontWeight: FontWeight.w800)),
        const SizedBox(height: 4),
        Text(item.store.name,
            textAlign: TextAlign.center,
            style: theme.textTheme.bodySmall?.copyWith(color: AppColors.secondaryText)),
        const SizedBox(height: 4),
        Text(item.store.category,
            textAlign: TextAlign.center,
            style: theme.textTheme.labelSmall
                ?.copyWith(color: theme.colorScheme.primary)),
      ]),
    );
  }
}
