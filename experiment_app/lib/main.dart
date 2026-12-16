import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'data.dart';
import 'menu_comparison.dart';
import 'recommendation.dart';
import 'conversation.dart';
import 'recommendation_loading.dart';
import 'experiment_tracking.dart';
import 'app_colors.dart';

void main() => runApp(const OneuleunApp());

const coral = AppColors.accent;
const ink = AppColors.text;

class OneuleunApp extends StatelessWidget {
  const OneuleunApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: '오늘은!', debugShowCheckedModeBanner: false,
    theme: ThemeData(useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(seedColor: coral).copyWith(
        surface: AppColors.card, onSurface: ink, onSurfaceVariant: AppColors.secondaryText,
        surfaceContainerHighest: AppColors.secondaryBackground, outline: AppColors.border),
      scaffoldBackgroundColor: AppColors.background,
      dividerColor: AppColors.border,
      chipTheme: const ChipThemeData(backgroundColor: AppColors.card, selectedColor: AppColors.selected,
        side: BorderSide(color: AppColors.border), labelStyle: TextStyle(color: ink)),
      appBarTheme: const AppBarTheme(backgroundColor: AppColors.background, foregroundColor: ink)),
    home: const Home(),
  );
}

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  late Future<Catalog> catalog;
  final cart = Cart();
  String category = '전체';
  String query = '';
  bool showReviews = false;
  Restaurant? selected;
  bool cartOpen = false;
  RecommendationInput recommendation = const RecommendationInput();
  List<MenuRecommendation>? comparison;
  String? comparisonMessage;
  bool recommendationLoading = false;
  MenuRecommendation? focusedMenu;
  final focusedMenuKey = GlobalKey();
  bool highlightMenu = false;
  Timer? highlightTimer;
  Timer? searchDebounce;
  @override
  void initState() { super.initState(); ExperimentTracking.start(); catalog = rootBundle.loadString('assets/restaurants.json').then((raw) => Catalog.fromJson(jsonDecode(raw) as Map<String, dynamic>)); }

  void goBack() {
    ExperimentTracking.event('navigation_back', {'cart_open': cartOpen, 'store': selected?.name, 'comparison_open': comparison != null});
    setState(() {
    if (cartOpen) {
      cartOpen = false;
    } else if (selected != null) {
      selected = null;
      focusedMenu = null;
      highlightMenu = false;
      highlightTimer?.cancel();
    } else {
      comparison = null;
    }
  });
  }

  @override
  void dispose() {
    highlightTimer?.cancel();
    searchDebounce?.cancel();
    super.dispose();
  }

  Future<void> add(Restaurant store, MenuItem menu) async {
    ExperimentTracking.event('cart_add_clicked', {'store_id': store.id, 'store': store.name, 'menu_id': menu.id, 'menu': menu.name, 'price': menu.price});
    if (cart.store != null && cart.store!.id != store.id) {
      final replace = await showDialog<bool>(context: context, builder: (dialogContext) => AlertDialog(
        title: const Text('장바구니를 비울까요?'),
        content: Text('${cart.store!.name}의 메뉴가 담겨 있어요. 다른 가게 메뉴를 담으려면 기존 메뉴를 비워야 해요.'),
        actions: [TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('취소')),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('비우고 담기'))]));
      if (replace != true || !mounted) { ExperimentTracking.event('cart_replace_declined'); return; }
      ExperimentTracking.event('cart_replaced', {'old_store': cart.store?.name, 'new_store': store.name});
      cart.clear();
    }
    setState(() => cart.add(store, menu));
    ExperimentTracking.event('cart_added', {'store_id': store.id, 'store': store.name, 'menu_id': menu.id, 'menu': menu.name, 'price': menu.price, 'quantity': cart.quantities[menu.id]});
    final viewCart = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('장바구니에 담겼습니다'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('계속 쇼핑'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('장바구니 확인하기'),
          ),
        ],
      ),
    );
    if (!mounted) return;
    if (viewCart == true) openCart();
  }

  void openCart() { ExperimentTracking.event('cart_opened', {'store': cart.store?.name, 'count': cart.count}); setState(() => cartOpen = true); }

  Future<void> openRecommendation(Catalog data) async {
    ExperimentTracking.event('recommendation_opened');
    final chosen = await Navigator.of(context).push<MenuRecommendation>(MaterialPageRoute(
      builder: (_) => ConversationPage(
        categories: data.categories,
        categoryIcon: storeIcon,
        onRecommend: (input, messages, cutoffs) => recommendConversation(data, input, messages, cutoffs),
      ),
    ));
    if (mounted && chosen != null) chooseRecommendation(chosen);
  }

  Future<ConversationRecommendations> recommendConversation(Catalog data, RecommendationInput input,
      List<Map<String, String>> messages, Map<String, int> cutoffs) async {
    ExperimentTracking.event('recommendation_submitted', {
      'input': messages.where((m) => m['role'] == 'user').map((m) => m['content']).join(' '),
      'categories': input.categories, 'budget': input.budget, 'party_size': input.partySize,
      'use_lora': input.useLora, 'use_gnn': input.useGnn,
    });
    if (!kIsWeb) return ConversationRecommendations(randomMenuRecommendations(data), null);
    final budget = switch (input.budget) {
      '1만원 이하' => 10000,
      '1만 5천원 이하' => 15000,
      '2만원 이하' => 20000,
      _ => null,
    };
    final budgetMin = input.budget == '2만원 이상' ? 20000 : null;
    final response = await http.post(
      Uri.base.resolve('/api/recommend'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'query': '추천', 'messages': messages, 'selection_cutoffs': cutoffs,
        'categories': input.categories, 'budget': budget, 'budget_min': budgetMin,
        'party_size': input.partySize, 'use_lora': input.useLora, 'use_gnn': input.useGnn}),
    ).timeout(const Duration(seconds: 300));
    final payload = jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
    if (response.statusCode != 200) throw Exception(payload['error'] ?? '추천을 불러오지 못했어요.');
    final items = <MenuRecommendation>[];
    for (final raw in (payload['items'] as List? ?? [])) {
      final item = raw as Map<String, dynamic>;
      final stores = data.restaurants.where((store) => store.id == item['restaurant_id']);
      if (stores.isEmpty) continue;
      final store = stores.first;
      final menus = store.menus.where((menu) => menu.id == item['menu_id']);
      if (menus.isEmpty) continue;
      items.add(MenuRecommendation(
        store, menus.first,
        evidence: ((item['evidence'] as List?) ?? []).map((e) => (e as Map<String, dynamic>)['quote']).whereType<String>().toList(),
        unknown: ((item['unknown'] as List?) ?? []).whereType<String>().toList(),
        conflicted: ((item['conflicted'] as List?) ?? []).whereType<String>().toList(),
        generalFoodInfo: item['general_food_info'] as String?,
        deliveryVerified: item['delivery_verified'] == true,
        ingredientRequested: item['ingredient_requested'] == true,
        ingredientMatch: item['ingredient_match'] == true,
      ));
    }
    final rawMessage = (payload['question'] as String?) ??
        ((payload['note'] as String?)?.isNotEmpty == true ? payload['note'] as String : null);
    final message = rawMessage?.replaceFirst(RegExp(r'^\[[^\]]+\]\s*'), '');
    return ConversationRecommendations(items, message);
  }

  void chooseRecommendation(MenuRecommendation item) {
    ExperimentTracking.event('recommendation_chosen', {'store_id': item.store.id, 'store': item.store.name, 'menu_id': item.menu.id, 'menu': item.menu.name, 'price': item.menu.price});
    highlightTimer?.cancel();
    setState(() {
      selected = item.store;
      showReviews = false;
      focusedMenu = item;
      highlightMenu = true;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final menuContext = focusedMenuKey.currentContext;
      if (!mounted || focusedMenu != item || menuContext == null) return;
      await Scrollable.ensureVisible(menuContext,
        alignment: 0.25, duration: const Duration(milliseconds: 350), curve: Curves.easeOut);
      if (!mounted || focusedMenu != item) return;
      highlightTimer = Timer(const Duration(seconds: 3), () => setState(() => highlightMenu = false));
    });
  }

  @override
  Widget build(BuildContext context) {
    final showWaiting = recommendationLoading;
    return PopScope(
    canPop: !showWaiting && !cartOpen && selected == null && comparison == null,
    onPopInvoked: (popped) {
      if (popped) return;
      if (!showWaiting) goBack();
    },
    child: Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: !showWaiting,
        leading: !showWaiting && (cartOpen || selected != null || comparison != null) ? BackButton(onPressed: goBack) : null,
        title: !showWaiting && (cartOpen || selected != null || comparison != null)
            ? Text(cartOpen ? '장바구니' : selected?.name ?? '메뉴 비교', overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w800))
            : null,
        actions: [
          if (!showWaiting && !cartOpen) IconButton(onPressed: openCart, tooltip: '장바구니',
          icon: Badge(isLabelVisible: cart.count > 0, label: Text('${cart.count}'), child: const Icon(Icons.shopping_bag_outlined))), const SizedBox(width: 8)],
      ),
      body: showWaiting ? RecommendationLoading(request: recommendation.request) : FutureBuilder<Catalog>(future: catalog, builder: (context, snapshot) {
        if (snapshot.hasError) return Center(child: Text('데이터를 불러오지 못했어요.\n${snapshot.error}'));
        if (!snapshot.hasData) return const Center(child: CircularProgressIndicator());
        final items = comparison;
        final comparing = items != null && !cartOpen && selected == null;
        return Center(child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: comparing ? 920 : 700),
          child: cartOpen ? cartPage() : selected != null ? storePage(selected!)
            : items != null ? MenuComparison(items: items, attributes: defaultComparisonAttributes,
                categoryIcon: storeIcon, onChoose: chooseRecommendation, message: comparisonMessage)
            : homePage(snapshot.data!),
        ));
      }),
      bottomNavigationBar: !showWaiting && selected != null && !cartOpen && cart.count > 0 ? SafeArea(child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 16), child: Center(heightFactor: 1, child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 660),
          child: FilledButton(onPressed: openCart, child: Padding(padding: const EdgeInsets.all(14), child: Text('장바구니 보기  ${cart.count}개 · ${won(cart.subtotal)}'))))))) : null,
    ));
  }

  Widget homePage(Catalog data) {
    final visible = data.restaurants.where((s) => (category == '전체' || s.category == category) &&
      (query.isEmpty || s.name.toLowerCase().contains(query.toLowerCase()) || s.menus.any((m) => m.name.toLowerCase().contains(query.toLowerCase())))).toList();
    return ListView(padding: const EdgeInsets.fromLTRB(20, 10, 20, 32), children: [
      recommendationHeader(data),
      const SizedBox(height: 24),
      TextField(onChanged: (value) { setState(() => query = value.trim()); searchDebounce?.cancel(); searchDebounce = Timer(const Duration(milliseconds: 400), () => ExperimentTracking.event('search_changed', {'query': value})); },
        decoration: InputDecoration(hintText: '가게 또는 메뉴 검색', prefixIcon: const Icon(Icons.search), filled: true, fillColor: AppColors.card,
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide.none))),
      const SizedBox(height: 20),
      Wrap(spacing: 8, runSpacing: 6, children: [for (final c in ['전체', ...data.categories])
        ConstrainedBox(constraints: const BoxConstraints(minHeight: 42), child: ChoiceChip(
          label: Text(c, textAlign: TextAlign.center),
          labelStyle: const TextStyle(color: ink, fontSize: 13, height: 1.25, fontWeight: FontWeight.w500),
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 6),
          selected: category == c, showCheckmark: false,
          onSelected: (_) { ExperimentTracking.event('category_selected', {'category': c}); setState(() => category = c); }))]),
      const SizedBox(height: 20), Text('가게 ${visible.length}곳', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 19)),
      const SizedBox(height: 8), if (visible.isEmpty) const Padding(padding: EdgeInsets.symmetric(vertical: 28), child: Text('검색 결과가 없어요.')),
      for (final s in visible) Card(color: AppColors.card, elevation: 0, margin: const EdgeInsets.only(bottom: 10),
        child: InkWell(borderRadius: BorderRadius.circular(12), onTap: () { ExperimentTracking.event('store_opened', {'store_id': s.id, 'store': s.name, 'search_query': query, 'category': category}); setState(() { selected = s; showReviews = false; }); },
          child: Padding(padding: const EdgeInsets.all(14), child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            storeIcon(s.category), const SizedBox(width: 14), Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(s.name, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800)), const SizedBox(height: 5),
              Text('${s.category} · ${distanceLabel(s.distance)}', style: const TextStyle(color: AppColors.secondaryText)),
              if (s.fee case final int fee) ...[
                const SizedBox(height: 5), Text('예상 배달비 ${won(fee)}', style: const TextStyle(fontSize: 13)),
              ],
            ])), const Icon(Icons.chevron_right, color: AppColors.secondaryText)]))))
    ]);
  }

  Widget recommendationHeader(Catalog data) => Column(
    children: [
      const Text.rich(
        TextSpan(children: [
          TextSpan(text: '오늘은'),
          TextSpan(text: '!', style: TextStyle(color: coral)),
        ]),
        textAlign: TextAlign.center,
        style: TextStyle(color: AppColors.text, fontSize: 38, fontWeight: FontWeight.w800),
      ),
      const SizedBox(height: 8),
      const Text('고르는 시간보다 맛있는 시간을.',
        textAlign: TextAlign.center,
        style: TextStyle(color: AppColors.text, fontSize: 16)),
      const SizedBox(height: 20),
      ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 536),
        child: Material(
          color: AppColors.card,
          elevation: 2,
          shadowColor: const Color(0x26000000),
          shape: const StadiumBorder(side: BorderSide(color: AppColors.border)),
          child: InkWell(
            customBorder: const StadiumBorder(),
            onTap: recommendationLoading ? null : () => openRecommendation(data),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
              child: Row(children: [
                const Icon(Icons.search_rounded, color: AppColors.text),
                const SizedBox(width: 10),
                Expanded(child: Text(
                  recommendationLoading ? '메뉴를 찾고 있어요…' : (recommendation.summary.isEmpty ? '오늘은 이 메뉴 어때요?' : recommendation.summary),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: AppColors.text, fontSize: 15, fontWeight: FontWeight.w600),
                )),
                const SizedBox(width: 8),
                const CircleAvatar(
                  radius: 19,
                  backgroundColor: coral,
                  foregroundColor: AppColors.text,
                  child: Icon(Icons.arrow_forward_rounded, size: 19),
                ),
              ]),
            ),
          ),
        ),
      ),
    ],
  );

  Widget storeIcon(String category) => Container(width: 58, height: 58, decoration: BoxDecoration(color: AppColors.selected, borderRadius: BorderRadius.circular(16)),
    child: Icon(switch(category) { '카페' => Icons.local_cafe_outlined, '피자' => Icons.local_pizza_outlined, '햄버거' => Icons.lunch_dining_outlined, _ => Icons.restaurant_outlined }, color: coral, size: 29));
  Widget storePage(Restaurant s) {
    final key = ValueKey(s.id);
    const padding = EdgeInsets.fromLTRB(20, 12, 20, 32);
    final children = <Widget>[
    Row(children: [storeIcon(s.category), const SizedBox(width: 14), Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(s.name, style: const TextStyle(fontSize: 23, fontWeight: FontWeight.w800))]))]),
    const SizedBox(height: 18), Text(s.address), const SizedBox(height: 6),
    if (s.fee case final int fee) Text('${distanceLabel(s.distance)} · 예상 배달비 ${won(fee)}'),
    const SizedBox(height: 20), Row(children: [
      Expanded(child: TextButton(onPressed: () { ExperimentTracking.event('store_tab_selected', {'store': s.name, 'tab': '메뉴'}); setState(() => showReviews = false); }, child: Text('메뉴', style: TextStyle(fontWeight: !showReviews ? FontWeight.bold : FontWeight.normal)))),
      Expanded(child: TextButton(onPressed: () { ExperimentTracking.event('store_tab_selected', {'store': s.name, 'tab': '리뷰'}); setState(() => showReviews = true); }, child: Text('리뷰', style: TextStyle(fontWeight: showReviews ? FontWeight.bold : FontWeight.normal)))),
    ]), const Divider(),
    if (showReviews) ...[
      const SizedBox(height: 20),
      if (s.averageRating case final double rating) ...[
        Text('평균 별점 ${rating.toStringAsFixed(2)} / 5',
          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 20)),
        const SizedBox(height: 18),
      ],
      if (s.excerpts.isEmpty) ...[
        const Text('수록된 리뷰가 아직 없어요.', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 17)),
      ] else ...[
        const Text('수록된 리뷰', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 18)),
        for (final review in s.excerpts) reviewCard(review),
      ],
    ] else ...[
    const SizedBox(height: 16), Text('메뉴 ${s.menus.length}', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 20)),
    const SizedBox(height: 8),
    for (final m in s.menus) menuCard(s, m),
    ],
    ];
    if (showReviews) return ListView(key: key, padding: padding, children: children);
    return SingleChildScrollView(
      key: key,
      padding: padding,
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
    );
  }

  Widget menuCard(Restaurant store, MenuItem menu) {
    final focused = identical(focusedMenu?.menu, menu);
    final highlighted = focused && highlightMenu;
    return Card(
      color: AppColors.card,
      elevation: 0,
      clipBehavior: Clip.antiAlias,
      child: AnimatedContainer(
        key: focused ? focusedMenuKey : null,
        duration: const Duration(milliseconds: 350),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: highlighted ? AppColors.selected : AppColors.card,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: highlighted ? coral : Colors.transparent, width: 2),
        ),
        child: Row(children: [
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(menu.name, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
            if (menu.description case final String description when description.isNotEmpty)
              Padding(padding: const EdgeInsets.only(top: 4),
                child: Text(description, style: const TextStyle(color: AppColors.secondaryText, fontSize: 13))),
            const SizedBox(height: 6),
            Text(menu.price == null ? '가격 미확인' : won(menu.price!)),
          ])),
          const SizedBox(width: 8),
          OutlinedButton(
            onPressed: menu.price == null || !store.canAdd ? null : () => add(store, menu),
            child: const Text('담기'),
          ),
        ]),
      ),
    );
  }

  Widget reviewCard(ReviewExcerpt review) => Card(
    color: AppColors.card,
    elevation: 0,
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (review.rating case final num rating) ...[
            Semantics(
              label: '별점 $rating / 5',
              excludeSemantics: true,
              child: Row(children: [
                for (var index = 0; index < 5; index++)
                  Icon(
                    switch (rating - index) {
                      >= 1 => Icons.star_rounded,
                      > 0 => Icons.star_half_rounded,
                      _ => Icons.star_border_rounded,
                    },
                    size: 19,
                    color: coral,
                  ),
              ]),
            ),
            const SizedBox(height: 8),
          ],
          Text(review.text, style: const TextStyle(fontSize: 16, height: 1.5)),
          if (review.keywords.isNotEmpty) ...[
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              children: [
                for (final keyword in review.keywords)
                  Text(
                    '#${keyword.replaceAll(RegExp(r'\s+'), '')}',
                    style: const TextStyle(color: Color(0xff9c3c2b), fontSize: 13, fontWeight: FontWeight.w600),
                  ),
              ],
            ),
          ],
        ],
      ),
    ),
  );

  Widget amount(String label, String value, {bool bold = false}) => Padding(padding: const EdgeInsets.symmetric(vertical: 7), child: Row(children: [
    Expanded(child: Text(label)), Text(value, style: TextStyle(fontSize: bold ? 19 : 15, fontWeight: bold ? FontWeight.w800 : FontWeight.w600))]));

  Widget cartPage() {
    final s = cart.store;
    if (s == null) return Center(child: Column(mainAxisSize: MainAxisSize.min, children: [const Icon(Icons.shopping_bag_outlined, size: 48, color: AppColors.secondaryText),
      const SizedBox(height: 12), const Text('장바구니가 비어 있어요'), TextButton(onPressed: goBack, child: const Text('가게 둘러보기'))]));
    return ListView(padding: const EdgeInsets.fromLTRB(20, 12, 20, 32), children: [
      Text(s.name, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w800)), const SizedBox(height: 12),
      for (final m in s.menus.where((item) => (cart.quantities[item.id] ?? 0) > 0)) Card(color: AppColors.card, elevation: 0,
        child: Padding(padding: const EdgeInsets.all(12), child: Row(children: [Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(m.name, style: const TextStyle(fontWeight: FontWeight.w700)), Text(won(m.price!))])),
          IconButton(tooltip: '수량 줄이기', onPressed: () { setState(() => cart.change(m, -1)); ExperimentTracking.event('cart_quantity_changed', {'store': s.name, 'menu_id': m.id, 'menu': m.name, 'delta': -1, 'quantity': cart.quantities[m.id] ?? 0}); }, icon: const Icon(Icons.remove_circle_outline)),
          Text('${cart.quantities[m.id]}'), IconButton(tooltip: '수량 늘리기', onPressed: () { setState(() => cart.change(m, 1)); ExperimentTracking.event('cart_quantity_changed', {'store': s.name, 'menu_id': m.id, 'menu': m.name, 'delta': 1, 'quantity': cart.quantities[m.id] ?? 0}); }, icon: const Icon(Icons.add_circle_outline))]))),
      const SizedBox(height: 20), const Text('결제 예정 금액', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800)), const SizedBox(height: 10),
      amount('메뉴 합계', won(cart.subtotal)),
      if (s.fee case final int fee) amount('예상 배달비 (${distanceLabel(s.distance)})', won(fee)),
      const Divider(), amount('총 금액', cart.total == null ? '—' : won(cart.total!), bold: true),
      const SizedBox(height: 15), const Text('임시 배달비: 기본 2,000원 + 직선거리 1km당 1,000원. 거리 요금은 100원 단위로 올림해요.', style: TextStyle(color: AppColors.secondaryText, fontSize: 13)),
      const SizedBox(height: 8), const Text('연구용 모의 장바구니이며 실제 주문과 결제는 진행되지 않아요.', style: TextStyle(color: AppColors.secondaryText, fontSize: 13)),
    ]);
  }
}
