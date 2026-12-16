enum DataStatus { verified, pending, incomplete }

class ReviewExcerpt {
  final String text;
  final num? rating;
  final List<String> keywords;
  ReviewExcerpt(Map<String, dynamic> data)
      : text = data['text'] as String,
        rating = data['rating'] as num?,
        keywords = ((data['keywords'] as List?) ?? []).cast<String>();
}

class ReviewStats {
  final String source;
  final num? rating;
  ReviewStats(Map<String, dynamic> data)
      : source = data['source'] as String,
        rating = data['average_rating'] as num?;
}

class MenuItem {
  final String id, name;
  final String? description;
  final int? price;
  MenuItem(Map<String, dynamic> data)
      : id = data['id'] as String,
        name = data['name'] as String,
        description = data['description'] as String?,
        price = (data['price_krw'] as num?)?.toInt();
}

class Restaurant {
  final String id, name, category, address;
  final int? distance;
  final bool? deliveryListed;
  final DataStatus status;
  final List<MenuItem> menus;
  final List<String> reviews;
  final List<ReviewExcerpt> excerpts;
  final List<ReviewStats> reviewSources;

  factory Restaurant(Map<String, dynamic> data, DataStatus status) {
    final reviewData = data['review_data'] as Map<String, dynamic>?;
    final research = reviewData?['research'] as Map<String, dynamic>?;
    final summaries = (research?['summaries'] ?? data['reviews']) as List? ?? [];
    final entries = (reviewData?['entries'] ?? data['review_excerpts']) as List? ?? [];
    final sourceStats = reviewData?['source_stats'] as List? ?? [
      for (final key in ['naver_review_stats', 'review_stats', 'polle_review_stats'])
        if (data[key] case final Map<String, dynamic> stats) stats,
    ];

    return Restaurant._(
      data,
      status,
      summaries.cast<Map<String, dynamic>>()
          .map((entry) => entry['summary_ko']).whereType<String>().toList(),
      entries.cast<Map<String, dynamic>>().map(ReviewExcerpt.new).toList(),
      sourceStats.cast<Map<String, dynamic>>().map(ReviewStats.new).toList(),
    );
  }

  Restaurant._(Map<String, dynamic> data, this.status, this.reviews,
      this.excerpts, this.reviewSources)
      : id = data['id'] as String,
        name = data['name'] as String,
        category = data['category'] as String,
        address = data['address'] as String? ?? '주소 미확인',
        distance = (data['straight_line_distance_m'] as num?)?.round(),
        deliveryListed = (data['delivery'] as Map<String, dynamic>?)?['listed_as_available'] as bool?,
        menus = ((data['menus'] as List?) ?? []).map((e) => MenuItem(e as Map<String, dynamic>)).toList();

  double? get averageRating {
    const sources = {'네이버 플레이스', '다이닝코드', '뽈레'};
    final ratings = <String, num>{
      for (final stats in reviewSources)
        if (stats.rating case final num rating when sources.contains(stats.source))
          stats.source: rating,
    };
    if (ratings.isEmpty) return null;
    return ratings.values.reduce((sum, rating) => sum + rating) / ratings.length;
  }
  bool get canAdd => status != DataStatus.incomplete;
  int? get fee => distance == null ? null : deliveryFee(distance!);
}

int deliveryFee(int distanceMetres) => 2000 + ((distanceMetres + 99) ~/ 100) * 100;
String won(int n) => '${n.toString().replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => ',')}원';
String distanceLabel(int? distance) => distance == null ? '거리 미확인' : '직선거리 ${(distance / 1000).toStringAsFixed(2)}km';

class Catalog {
  final List<Restaurant> restaurants;
  final List<String> categories;
  Catalog(this.restaurants, this.categories);
  factory Catalog.fromJson(Map<String, dynamic> data) {
    List<Restaurant> section(String key, DataStatus status) =>
        ((data[key] as List?) ?? []).map((item) => Restaurant(item as Map<String, dynamic>, status)).toList();
    final categories = ((data['metadata'] as Map<String, dynamic>)['allowed_categories'] as List).cast<String>();
    return Catalog([...section('restaurants', DataStatus.verified), ...section('candidates_pending_verification', DataStatus.pending)], categories);
  }
}

class Cart {
  Restaurant? store;
  final Map<String, int> quantities = {};
  int get count => quantities.values.fold(0, (a, b) => a + b);
  int get subtotal => store?.menus.fold<int>(0, (sum, item) => sum + (item.price ?? 0) * (quantities[item.id] ?? 0)) ?? 0;
  int? get total => store?.fee == null ? null : subtotal + store!.fee!;
  void clear() { quantities.clear(); store = null; }
  void add(Restaurant restaurant, MenuItem menu) {
    if (store != null && store!.id != restaurant.id) throw StateError('장바구니는 한 가게만 담을 수 있습니다.');
    if (!restaurant.canAdd || menu.price == null) throw StateError('확인되지 않은 메뉴입니다.');
    store = restaurant;
    quantities[menu.id] = (quantities[menu.id] ?? 0) + 1;
  }
  void change(MenuItem menu, int delta) {
    final current = quantities[menu.id] ?? 0;
    if (current == 0) return;
    final next = current + delta;
    if (next <= 0) { quantities.remove(menu.id); } else { quantities[menu.id] = next; }
    if (quantities.isEmpty) store = null;
  }
}
