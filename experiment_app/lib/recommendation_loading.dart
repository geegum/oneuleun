import 'dart:async';

import 'package:flutter/material.dart';
import 'app_colors.dart';

/// Shown for the lifetime of the request; the server does not report progress.
class RecommendationLoading extends StatefulWidget {
  final String request;
  const RecommendationLoading({super.key, required this.request});

  @override
  State<RecommendationLoading> createState() => _RecommendationLoadingState();
}

class _RecommendationLoadingState extends State<RecommendationLoading> {
  Timer? _longWaitTimer;
  bool _takingLonger = false;

  @override
  void initState() {
    super.initState();
    _longWaitTimer = Timer(const Duration(seconds: 25), () {
      if (mounted) setState(() => _takingLonger = true);
    });
  }

  @override
  void dispose() {
    _longWaitTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    const coral = AppColors.accent;
    const ink = AppColors.text;
    final request = widget.request.trim();
    return SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(24, 12, 24, 40),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const SizedBox(height: 12),
                Container(
                  width: 132,
                  height: 132,
                  decoration: const BoxDecoration(
                    color: AppColors.selected,
                    shape: BoxShape.circle,
                  ),
                  child: const Stack(
                    alignment: Alignment.center,
                    children: [
                      Icon(Icons.restaurant_outlined, size: 62, color: coral),
                      Positioned(
                        top: 25,
                        right: 25,
                        child: Icon(Icons.auto_awesome_rounded,
                            size: 20, color: coral),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 30),
                const Text('오늘의 메뉴를\n찾고 있어요',
                    textAlign: TextAlign.center,
                    style: TextStyle(
                      color: ink,
                      fontSize: 26,
                      height: 1.35,
                      fontWeight: FontWeight.w800,
                    )),
                const SizedBox(height: 12),
                const Text('입력하신 조건에 맞는 메뉴를 살펴보고 있어요.\n결과가 나오면 바로 보여드릴게요.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppColors.secondaryText, fontSize: 15, height: 1.6)),
                const SizedBox(height: 28),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
                  decoration: BoxDecoration(
                    color: AppColors.card,
                    borderRadius: BorderRadius.circular(20),
                    border: Border.all(color: AppColors.border),
                  ),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    if (request.isNotEmpty) ...[
                      const Text('이런 메뉴를 찾고 있어요',
                          style: TextStyle(color: AppColors.secondaryText, fontSize: 13, fontWeight: FontWeight.w600)),
                      const SizedBox(height: 6),
                      Text(request,
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(color: ink, fontSize: 15, height: 1.4, fontWeight: FontWeight.w700)),
                      const SizedBox(height: 18),
                    ],
                    Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
                      const SizedBox(width: 19, height: 19, child: CircularProgressIndicator(
                        strokeWidth: 2.5, color: coral, backgroundColor: AppColors.selected,
                        semanticsLabel: '메뉴 추천을 준비하고 있어요',
                      )),
                      const SizedBox(width: 12),
                      Expanded(child: Text(
                        _takingLonger
                            ? '아직 메뉴를 찾고 있어요. 조금만 더 기다려 주세요.'
                            : '메뉴를 찾는 데 잠시 시간이 걸릴 수 있어요.',
                        style: const TextStyle(color: AppColors.secondaryText, fontSize: 13, height: 1.5),
                      )),
                    ]),
                  ]),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
