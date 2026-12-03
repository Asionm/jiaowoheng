import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/rendering.dart';
import 'package:material_ui/material_ui.dart';

import 'components.dart';

part 'card_stack_render.dart';

/// Modules supply a unique stable identifier and their own card widget.
class CardStackEntry {
  const CardStackEntry(this.id, this.builder);
  final String id;
  final Widget Function(bool active) builder;
}

/// A deck of real module cards. Only its foreground card accepts input.
class AppCardStack extends StatefulWidget {
  const AppCardStack({required this.cards, this.preferredId, super.key});
  final List<CardStackEntry> cards;
  final String? preferredId;
  @override
  State<AppCardStack> createState() => _AppCardStackState();
}

class _AppCardStackState extends State<AppCardStack>
    with SingleTickerProviderStateMixin {
  late final AnimationController _settle = AnimationController(vsync: this)
    ..addListener(() => _motion.setProgress(_settle.value));
  final _motion = _DeckMotion();
  String? _selected;
  bool _acceptDrag = false;
  int _epoch = 0;
  int get _index {
    final index = widget.cards.indexWhere((entry) => entry.id == _selected);
    return index < 0 ? 0 : index;
  }

  bool get _paging =>
      _motion.swap != null && _motion.swap!.from != _motion.swap!.to;

  @override
  void initState() {
    super.initState();
    _selected = widget.preferredId;
  }

  @override
  void didUpdateWidget(AppCardStack oldWidget) {
    super.didUpdateWidget(oldWidget);
    final idsChanged =
        oldWidget.cards.map((e) => e.id).join('|') !=
        widget.cards.map((e) => e.id).join('|');
    if (idsChanged || widget.preferredId != oldWidget.preferredId) {
      _epoch++;
      _settle.stop();
      _motion.reset();
      if (widget.preferredId != null &&
          widget.preferredId != oldWidget.preferredId) {
        _selected = widget.preferredId;
      }
    }
  }

  void _startDrag() {
    _acceptDrag = !_paging;
    if (!_acceptDrag) return;
    // A short return animation can be picked up at its current position.
    final dx = _motion.currentDrag;
    _epoch++;
    _settle.stop();
    _motion.beginDrag(dx);
  }

  void _endDrag(DragEndDetails details) {
    if (!_acceptDrag) return;
    _acceptDrag = false;
    final speed = details.primaryVelocity ?? 0;
    final dx = _motion.drag;
    if (dx.abs() >= 56 || speed.abs() >= 450) {
      _move((dx.abs() >= 56 ? dx : speed) < 0 ? 1 : -1);
    } else {
      _animate(_index, _motion.direction);
    }
  }

  void _move(int direction) {
    if (_paging || widget.cards.length < 2) return;
    _animate((_index + direction) % widget.cards.length, direction);
  }

  Future<void> _animate(int target, int direction) async {
    final from = _index;
    final targetId = widget.cards[target].id;
    final paging = from != target;
    if (paging) FocusScope.of(context).unfocus();
    if (MediaQuery.disableAnimationsOf(context)) {
      setState(() {
        _selected = targetId;
        _motion.direction = direction;
        _motion.reset();
      });
      return;
    }
    final ticket = ++_epoch;
    if (paging) {
      setState(() => _motion.beginSwap(from, target, direction));
    } else {
      _motion.beginSwap(from, target, direction);
    }
    _settle.duration = Duration(milliseconds: paging ? 240 : 160);
    try {
      await _settle.forward(from: 0).orCancel;
    } on TickerCanceled {
      return;
    }
    if (!mounted || ticket != _epoch) return;
    if (paging) {
      setState(() {
        _selected = targetId;
        _motion.reset();
      });
    } else {
      _motion.reset();
    }
  }

  @override
  void dispose() {
    _epoch++;
    _settle.dispose();
    _motion.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (widget.cards.isEmpty) return const SizedBox.shrink();
    final index = _index;
    final multiple = widget.cards.length > 1;
    _motion.configure(index, widget.cards.length);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        GestureDetector(
          behavior: HitTestBehavior.opaque,
          onHorizontalDragStart: multiple ? (_) => _startDrag() : null,
          onHorizontalDragUpdate: multiple
              ? (details) {
                  if (_acceptDrag) {
                    _motion.setDrag(_motion.drag + details.delta.dx);
                  }
                }
              : null,
          onHorizontalDragEnd: multiple ? _endDrag : null,
          onHorizontalDragCancel: multiple
              ? () {
                  if (_acceptDrag) {
                    _acceptDrag = false;
                    _animate(index, _motion.direction);
                  }
                }
              : null,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(8, 12, 8, 16),
            child: _CardDeck(
              motion: _motion,
              children: [
                for (var i = 0; i < widget.cards.length; i++)
                  _CardBody(
                    key: ValueKey(widget.cards[i].id),
                    entry: widget.cards[i],
                    active: !_paging && i == index,
                  ),
              ],
            ),
          ),
        ),
        if (multiple)
          Row(
            mainAxisAlignment: MainAxisAlignment.end,
            children: [
              IconButton(
                tooltip: '上一张卡片',
                onPressed: _paging ? null : () => _move(-1),
                icon: const Icon(Icons.chevron_left_rounded),
              ),
              Semantics(
                liveRegion: true,
                label: '第 ${index + 1} 张，共 ${widget.cards.length} 张',
                child: ExcludeSemantics(
                  child: Text(
                    '${index + 1} / ${widget.cards.length}',
                    style: const TextStyle(color: muted, fontSize: 12),
                  ),
                ),
              ),
              IconButton(
                tooltip: '下一张卡片',
                onPressed: _paging ? null : () => _move(1),
                icon: const Icon(Icons.chevron_right_rounded),
              ),
            ],
          ),
      ],
    );
  }
}

/// Rebuild content for a source update or foreground change, never for a drag tick.
class _CardBody extends StatefulWidget {
  const _CardBody({required this.entry, required this.active, super.key});
  final CardStackEntry entry;
  final bool active;
  @override
  State<_CardBody> createState() => _CardBodyState();
}

class _CardBodyState extends State<_CardBody> {
  late Widget _body = widget.entry.builder(widget.active);
  @override
  void didUpdateWidget(_CardBody oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.entry != widget.entry || oldWidget.active != widget.active) {
      _body = widget.entry.builder(widget.active);
    }
  }

  @override
  Widget build(BuildContext context) => RepaintBoundary(
    child: IgnorePointer(
      ignoring: !widget.active,
      child: ExcludeSemantics(
        excluding: !widget.active,
        child: ExcludeFocus(
          excluding: !widget.active,
          child: TickerMode(
            enabled: widget.active,
            child: DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(20),
                boxShadow: [
                  BoxShadow(
                    color: forest.withValues(alpha: .12),
                    blurRadius: 12,
                    offset: const Offset(0, 5),
                  ),
                ],
              ),
              child: Stack(
                fit: StackFit.passthrough,
                children: [
                  _body,
                  if (widget.active)
                    Positioned(
                      top: 0,
                      left: 0,
                      right: 0,
                      child: SizedBox(
                        key: ValueKey('card-stack-front-${widget.entry.id}'),
                        height: 0,
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
