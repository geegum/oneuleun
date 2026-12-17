class RecommendationInput {
  final String request;
  final String? partySize;
  final String? budget;
  final List<String> categories;
  final bool useLora;
  final bool useGnn;

  const RecommendationInput({
    this.request = '',
    this.partySize,
    this.budget,
    this.categories = const [],
    this.useLora = true,
    this.useGnn = true,
  });

  String get summary => [
        if (request.isNotEmpty) request,
        if (partySize case final String size) size,
        if (budget case final String limit) limit,
        ...categories,
        if (!useLora) 'LoRA 미적용',
        if (!useGnn) 'GNN 미적용',
      ].join(' · ');
}
