import 'dart:convert';
import 'dart:math' as math;
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'app_colors.dart';
import 'package:http/http.dart' as http;
import 'data.dart';
import 'experiment_tracking.dart';
import 'menu_comparison.dart';
import 'recommendation.dart';

class ConversationRecommendations {
  final List<MenuRecommendation> items;
  final String? message;
  const ConversationRecommendations(this.items, this.message);
}

typedef RecommendInConversation = Future<ConversationRecommendations> Function(
  RecommendationInput input, List<Map<String, String>> messages, Map<String, int> cutoffs);

class ConversationPage extends StatefulWidget {
  final List<String> categories;
  final RecommendInConversation onRecommend;
  final Widget Function(String) categoryIcon;
  const ConversationPage({super.key, required this.categories, required this.onRecommend, required this.categoryIcon});

  @override
  State<ConversationPage> createState() => _ConversationPageState();
}

class _Message {
  final String role;
  final String text;
  _Message(this.role, this.text);
}

class _ConversationPageState extends State<ConversationPage> {
  final messages = <Map<String, String>>[];
  final entries = <Object>[_Message('assistant', '오늘 어떤 음식이 당기세요?\n원하는 음식이나 상황을 편하게 말해 주세요.')];
  final input = TextEditingController();
  late final FocusNode composerFocus;
  final scroll = ScrollController();
  final selectedCategories = <String>{};
  final cutoffs = <String, int>{};
  String? party;
  String? budget;
  List<String> suggestions = [];
  bool waiting = false;
  bool recommending = false;
  String? error;
  bool chatFailed = false;
  int chatVersion = 0;
  bool sendAfterComposition = false;
  static const maxTurns = 40;

  RecommendationInput get conditions => RecommendationInput(
    partySize: party, budget: budget, categories: selectedCategories.toList());

  Map<String, Object?> get selections => {'party_size': party, 'budget': budget, 'categories': selectedCategories.toList()};

  @override
  void initState() {
    super.initState();
    composerFocus = FocusNode(onKeyEvent: handleComposerKey);
    input.addListener(handleCompositionChange);
    ExperimentTracking.event('conversation_started');
  }

  @override
  void dispose() {
    input.removeListener(handleCompositionChange);
    composerFocus.dispose();
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  void scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && scroll.hasClients) {
        scroll.animateTo(scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
      }
    });
  }

  void addMessage(String role, String text) {
    messages.add({'role': role, 'content': text});
    entries.add(_Message(role, text));
  }

  void send([String? choice]) {
    sendAfterComposition = false;
    final text = (choice ?? input.text).trim();
    if (text.isEmpty || waiting || recommending || messages.length >= maxTurns - 1) return;
    setState(() { addMessage('user', text); input.clear(); suggestions = []; error = null; });
    ExperimentTracking.event('conversation_message', {'text': text});
    scrollToEnd();
    ask();
  }

  void handleCompositionChange() {
    if (!sendAfterComposition) return;
    final composing = input.value.composing;
    if (composing.isValid && !composing.isCollapsed) return;
    sendAfterComposition = false;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && composerFocus.hasFocus) send();
    });
  }

  KeyEventResult handleComposerKey(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent ||
        (event.logicalKey != LogicalKeyboardKey.enter && event.logicalKey != LogicalKeyboardKey.numpadEnter)) {
      return KeyEventResult.ignored;
    }
    final keyboard = HardwareKeyboard.instance;
    final composing = input.value.composing;
    if (keyboard.isShiftPressed || keyboard.isControlPressed || keyboard.isAltPressed || keyboard.isMetaPressed) {
      return KeyEventResult.ignored;
    }
    if (composing.isValid && !composing.isCollapsed) {
      sendAfterComposition = true;
      return KeyEventResult.ignored;
    }
    send();
    return KeyEventResult.handled;
  }

  Future<void> ask() async {
    if (waiting || recommending || messages.length >= maxTurns) return;
    final version = ++chatVersion;
    setState(() { waiting = true; error = null; chatFailed = false; });
    try {
      final response = await http.post(Uri.base.resolve('/api/chat'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'selections': selections, 'messages': messages}),
      ).timeout(const Duration(seconds: 120));
      final body = jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
      if (response.statusCode != 200 || body['reply'] is! String || (body['reply'] as String).trim().isEmpty) {
        throw StateError('답변을 불러오지 못했어요.');
      }
      if (!mounted || version != chatVersion) return;
      final reply = (body['reply'] as String).trim();
      setState(() {
        addMessage('assistant', reply);
        suggestions = (body['suggestions'] as List? ?? []).whereType<String>().take(3).toList();
      });
      ExperimentTracking.event('conversation_reply', {'text': reply});
      scrollToEnd();
      if (body['recommend_now'] == true && entries.any((entry) => entry is ConversationRecommendations)) {
        await recommend();
      }
    } catch (_) {
      if (!mounted || version != chatVersion) return;
      setState(() { error = '답변을 불러오지 못했어요. 다시 시도하거나 바로 추천받을 수 있어요.'; chatFailed = true; });
      ExperimentTracking.event('conversation_error');
    } finally {
      if (mounted && version == chatVersion) setState(() => waiting = false);
    }
  }

  Future<void> recommend() async {
    if (recommending) return;
    sendAfterComposition = false;
    final draft = input.text.trim();
    if (draft.isNotEmpty && messages.length >= maxTurns) {
      setState(() => error = '대화가 길어졌어요. 새 대화를 시작해 주세요.');
      return;
    }
    if (draft.isNotEmpty) {
      setState(() { addMessage('user', draft); input.clear(); });
      ExperimentTracking.event('conversation_message', {'text': draft});
    }
    final requestMessages = messages.map((m) => Map<String, String>.from(m)).toList();
    final requestConditions = conditions;
    final requestCutoffs = Map<String, int>.from(cutoffs);
    ++chatVersion;
    setState(() { waiting = false; recommending = true; suggestions = []; error = null; chatFailed = false; });
    scrollToEnd();
    final stopwatch = Stopwatch()..start();
    try {
      final result = await widget.onRecommend(requestConditions, requestMessages, requestCutoffs);
      if (!mounted) return;
      setState(() {
        entries.add(result);
        if (messages.length < maxTurns) {
          final names = result.items.map((i) => '${i.menu.name} (${i.menu.price == null ? '가격 미확인' : won(i.menu.price!)})').join(', ');
          messages.add({'role': 'assistant', 'content': names.isEmpty ? '추천 결과가 없었습니다.' : '추천한 메뉴: $names'});
        }
      });
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) ExperimentTracking.event('recommendation_displayed', {'wait_ms': stopwatch.elapsedMilliseconds,
          'items': result.items.map((i) => {'store': i.store.name, 'menu': i.menu.name}).toList(), 'message': result.message});
      });
      scrollToEnd();
    } catch (_) {
      if (!mounted) return;
      setState(() => error = '추천을 불러오지 못했어요. 잠시 후 다시 시도해 주세요.');
      ExperimentTracking.event('recommendation_error_displayed', {'wait_ms': stopwatch.elapsedMilliseconds});
    } finally {
      if (mounted) setState(() => recommending = false);
    }
  }

  Future<void> compare(ConversationRecommendations result) async {
    final chosen = await Navigator.of(context).push<MenuRecommendation>(MaterialPageRoute(builder: (context) => Scaffold(
      appBar: AppBar(title: const Text('메뉴 비교')),
      body: Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 920), child: MenuComparison(
        items: result.items, attributes: defaultComparisonAttributes, categoryIcon: widget.categoryIcon,
        message: result.message, onChoose: (item) => Navigator.pop(context, item)))),
    )));
    if (mounted && chosen != null) Navigator.pop(context, chosen);
  }

  void conditionChanged(String key) {
    cutoffs[key] = messages.length;
    if (key == 'budget') cutoffs['budget_min'] = messages.length;
    ExperimentTracking.event('recommendation_conditions', {'input': input.text, ...selections});
  }

  Widget conditionRow({required String label, required List<String> options,
      required bool Function(String) isSelected, required ValueChanged<String> onTap}) {
    return Padding(padding: const EdgeInsets.only(top: 2), child: Row(children: [
      SizedBox(width: 68, child: Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.secondaryText))),
      Expanded(child: ScrollConfiguration(
        behavior: ScrollConfiguration.of(context).copyWith(dragDevices: {PointerDeviceKind.touch, PointerDeviceKind.mouse, PointerDeviceKind.trackpad}),
        child: SingleChildScrollView(scrollDirection: Axis.horizontal, child: Row(children: [
          for (final option in options) Padding(padding: const EdgeInsets.only(right: 7), child: FilterChip(
            label: Text(option), selected: isSelected(option), onSelected: (_) => onTap(option),
            showCheckmark: false, backgroundColor: AppColors.card, selectedColor: AppColors.selected,
            side: BorderSide(color: isSelected(option) ? AppColors.accent : AppColors.border),
            labelStyle: TextStyle(color: AppColors.text, fontSize: 13, fontWeight: isSelected(option) ? FontWeight.w700 : FontWeight.w500),
            visualDensity: VisualDensity.compact,
          )),
        ])),
      )),
    ]));
  }

  Widget conditionsPanel(double availableHeight) {
    final selected = [if (party != null) party!, if (budget != null) budget!, ...selectedCategories];
    if (MediaQuery.viewInsetsOf(context).bottom > 0) {
      return Padding(padding: const EdgeInsets.fromLTRB(20, 12, 20, 12), child: Row(children: [
        const Text('선택한 조건', style: TextStyle(color: AppColors.secondaryText, fontSize: 12, fontWeight: FontWeight.w700)),
        const SizedBox(width: 10),
        Expanded(child: Text(selected.isEmpty ? '아직 없어요' : selected.join(' · '), maxLines: 1, overflow: TextOverflow.ellipsis,
          style: const TextStyle(color: AppColors.text, fontSize: 12))),
      ]));
    }
    return Padding(padding: const EdgeInsets.fromLTRB(20, 17, 20, 12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Row(children: [
        Expanded(child: Text('원하는 조건을 골라주세요', style: TextStyle(color: AppColors.text, fontWeight: FontWeight.w800, fontSize: 15))),
        Text('선택사항', style: TextStyle(color: AppColors.secondaryText, fontSize: 12)),
      ]),
      const SizedBox(height: 5),
      ConstrainedBox(constraints: BoxConstraints(maxHeight: availableHeight < 560 ? 110 : 170),
        child: SingleChildScrollView(child: Column(children: [
          conditionRow(label: '인원', options: const ['혼밥', '2명', '3명 이상'], isSelected: (v) => party == v,
            onTap: (v) => setState(() { party = party == v ? null : v; conditionChanged('party_size'); })),
          conditionRow(label: '1개 예산', options: const ['1만원 이하', '1만 5천원 이하', '2만원 이하', '2만원 이상'], isSelected: (v) => budget == v,
            onTap: (v) => setState(() { budget = budget == v ? null : v; conditionChanged('budget'); })),
          conditionRow(label: '음식 종류', options: widget.categories, isSelected: selectedCategories.contains,
            onTap: (v) => setState(() { if (!selectedCategories.add(v)) selectedCategories.remove(v); conditionChanged('categories'); })),
        ]))),
      const Padding(padding: EdgeInsets.only(left: 68, top: 1), child: Text('음식 종류는 여러 개 선택할 수 있어요',
        style: TextStyle(fontSize: 11, color: AppColors.secondaryText))),
    ]));
  }

  Widget exampleChip(String text) => ActionChip(
    label: Text(text), labelStyle: const TextStyle(color: AppColors.secondaryText, fontSize: 12),
    backgroundColor: AppColors.card, side: const BorderSide(color: AppColors.border),
    onPressed: recommending || waiting ? null : () => send(text));

  Widget chatMessages() => ListView.builder(controller: scroll, padding: const EdgeInsets.fromLTRB(20, 20, 20, 20),
    itemCount: entries.length + (waiting || recommending ? 1 : 0),
    itemBuilder: (context, index) {
      if (index == entries.length) return Padding(padding: const EdgeInsets.only(left: 42, top: 8), child: Row(children: [
        const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.accent)),
        const SizedBox(width: 9), Expanded(child: Text(recommending ? '조건에 맞는 메뉴를 찾고 있어요' : '답변을 생각하고 있어요',
          style: const TextStyle(color: AppColors.secondaryText, fontSize: 13))),
      ]));
      final entry = entries[index];
      if (entry is ConversationRecommendations) return recommendationCards(entry);
      final message = entry as _Message;
      final user = message.role == 'user';
      final bubble = Container(
        constraints: const BoxConstraints(maxWidth: 480), padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
        decoration: BoxDecoration(color: user ? AppColors.selected : AppColors.card,
          borderRadius: BorderRadius.circular(18), border: Border.all(color: AppColors.border)),
        child: Text(message.text, style: const TextStyle(color: AppColors.text, fontSize: 14, height: 1.5)));
      if (user) return Align(alignment: Alignment.centerRight, child: Padding(padding: const EdgeInsets.only(bottom: 16), child: bubble));
      return Padding(padding: const EdgeInsets.only(bottom: 16), child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(width: 32, height: 32, decoration: const BoxDecoration(color: AppColors.selected, shape: BoxShape.circle),
          child: const Icon(Icons.restaurant_rounded, size: 17, color: AppColors.accent)),
        const SizedBox(width: 10),
        Flexible(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Padding(padding: EdgeInsets.only(left: 2, bottom: 6), child: Text('오늘은',
            style: TextStyle(color: AppColors.secondaryText, fontSize: 12, fontWeight: FontWeight.w700))),
          bubble,
          if (index == 0 && messages.isEmpty && !waiting && !recommending) ...[
            const SizedBox(height: 8),
            Wrap(spacing: 6, runSpacing: 0, children: [exampleChip('따뜻한 국물'), exampleChip('가볍게 먹고 싶어'), exampleChip('아직 고민 중')]),
          ],
        ])),
      ]));
    });

  Widget composer() => Container(
    padding: const EdgeInsets.fromLTRB(16, 12, 16, 14),
    decoration: const BoxDecoration(color: AppColors.card, border: Border(top: BorderSide(color: AppColors.border))),
    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
      TextField(
        controller: input, focusNode: composerFocus, maxLength: 400, minLines: 1, maxLines: 3, enabled: messages.length < maxTurns,
        cursorColor: AppColors.accent, style: const TextStyle(color: AppColors.text, fontSize: 14),
        keyboardType: TextInputType.multiline, textInputAction: TextInputAction.newline,
        decoration: InputDecoration(hintText: '원하는 음식이나 상황을 말해 주세요', counterText: '',
          hintStyle: const TextStyle(color: AppColors.secondaryText), filled: true, fillColor: AppColors.background,
          contentPadding: const EdgeInsets.fromLTRB(15, 12, 8, 12),
          enabledBorder: const OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(16)), borderSide: BorderSide(color: AppColors.border)),
          focusedBorder: const OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(16)), borderSide: BorderSide(color: AppColors.accent, width: 1.5)),
          disabledBorder: const OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(16)), borderSide: BorderSide(color: AppColors.border)),
          suffixIcon: IconButton(onPressed: waiting || recommending ? null : send, tooltip: '메시지 보내기',
            color: AppColors.accent, disabledColor: AppColors.secondaryText,
            icon: const Icon(Icons.send_rounded, size: 21)),
        )),
      const SizedBox(height: 10),
      Row(children: [
        const Expanded(child: Text('조건만 골라도 바로 추천받을 수 있어요',
          style: TextStyle(color: AppColors.secondaryText, fontSize: 11))),
        const SizedBox(width: 8),
        FilledButton.icon(onPressed: recommending ? null : recommend,
          style: FilledButton.styleFrom(backgroundColor: AppColors.accent, foregroundColor: AppColors.text,
            disabledBackgroundColor: AppColors.secondaryBackground, disabledForegroundColor: AppColors.secondaryText,
            minimumSize: const Size(0, 44), padding: const EdgeInsets.symmetric(horizontal: 16)),
          icon: const Icon(Icons.auto_awesome_rounded, size: 16),
          label: const Text('메뉴 추천받기', style: TextStyle(fontWeight: FontWeight.w800))),
      ]),
    ]),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: AppColors.background,
    body: SafeArea(child: LayoutBuilder(builder: (context, constraints) {
      final narrow = constraints.maxWidth < 600;
      final keyboardOpen = MediaQuery.viewInsetsOf(context).bottom > 0;
      final horizontal = narrow ? 12.0 : 24.0;
      final vertical = keyboardOpen ? 4.0 : (narrow ? 10.0 : 24.0);
      final height = math.max(0.0, math.min(760.0, constraints.maxHeight - vertical * 2));
      return Center(child: Padding(padding: EdgeInsets.symmetric(horizontal: horizontal, vertical: vertical), child: SizedBox(
        width: 760, height: height, child: Column(children: [
          Row(children: [
            IconButton(onPressed: () => Navigator.maybePop(context), tooltip: '뒤로 가기',
              icon: const Icon(Icons.arrow_back_rounded), color: AppColors.text),
            const SizedBox(width: 4),
            const Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('오늘은, 같이 골라요', style: TextStyle(color: AppColors.text, fontSize: 20, fontWeight: FontWeight.w800)),
              Text('어떤 한 끼가 좋을지 함께 찾아봐요', style: TextStyle(color: AppColors.secondaryText, fontSize: 12)),
            ])),
          ]),
          SizedBox(height: keyboardOpen ? 4 : 14),
          Expanded(child: Container(
            decoration: BoxDecoration(color: AppColors.card, borderRadius: BorderRadius.circular(22),
              border: Border.all(color: AppColors.border),
              boxShadow: const [BoxShadow(color: Color(0x0c272c2a), blurRadius: 24, offset: Offset(0, 8))]),
            clipBehavior: Clip.antiAlias,
            child: Column(children: [
              conditionsPanel(constraints.maxHeight),
              const Divider(height: 1, color: AppColors.border),
              Expanded(child: ColoredBox(color: AppColors.background, child: chatMessages())),
              if (suggestions.isNotEmpty) Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: Align(alignment: Alignment.centerLeft,
                child: Wrap(spacing: 6, children: [for (final s in suggestions) exampleChip(s)]))),
              if (error != null) Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
              if (chatFailed) TextButton(onPressed: ask, style: TextButton.styleFrom(foregroundColor: AppColors.accent), child: const Text('답변 다시 받기')),
              if (messages.length >= maxTurns - 1) const Padding(padding: EdgeInsets.symmetric(horizontal: 16), child: Text('대화가 길어졌어요. 지금까지의 내용으로 추천받거나 새 대화를 시작해 주세요.', style: TextStyle(fontSize: 12, color: AppColors.secondaryText))),
              composer(),
            ]))),
        ]))));
    })),
  );

  Widget recommendationCards(ConversationRecommendations result) => Align(alignment: Alignment.centerLeft, child: Container(
    constraints: const BoxConstraints(maxWidth: 480), margin: const EdgeInsets.only(bottom: 12), padding: const EdgeInsets.all(14),
    decoration: BoxDecoration(color: AppColors.card, borderRadius: BorderRadius.circular(18), border: Border.all(color: AppColors.border)),
    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(result.items.isEmpty ? '조건에 맞는 메뉴를 찾지 못했어요.' : '이런 메뉴는 어떠세요?', style: const TextStyle(color: AppColors.text, fontWeight: FontWeight.w800)),
      if (result.message != null && result.message!.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 8), child: Text(result.message!, style: const TextStyle(fontSize: 12, color: AppColors.secondaryText))),
      for (final item in result.items) Padding(padding: const EdgeInsets.only(top: 8), child: Container(
        padding: const EdgeInsets.all(12), decoration: BoxDecoration(color: AppColors.secondaryBackground, borderRadius: BorderRadius.circular(12)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(item.menu.name, style: const TextStyle(color: AppColors.text, fontWeight: FontWeight.w700)),
          const SizedBox(height: 4), Text('${item.store.name} · ${item.menu.price == null ? '가격 미확인' : won(item.menu.price!)}', style: const TextStyle(fontSize: 12, color: AppColors.secondaryText)),
        ]))),
      if (result.items.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 10), child: OutlinedButton(
        onPressed: () => compare(result), style: OutlinedButton.styleFrom(foregroundColor: AppColors.text, side: const BorderSide(color: AppColors.border)),
        child: const Text('메뉴 비교하기'))),
      const SizedBox(height: 4),
      const Text('다른 메뉴를 원하면 아래에 말씀해 주세요.', style: TextStyle(fontSize: 12, color: AppColors.secondaryText)),
    ]),
  ));
}
