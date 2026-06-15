"""Tests for the eval metrics (Prompt 8)."""

from eval.metrics import score


def test_perfect_predictions():
    cm = score([(True, True), (True, True), (False, False)])
    assert cm.precision == 1.0
    assert cm.recall == 1.0
    assert cm.f1 == 1.0


def test_mixed_predictions():
    # 2 buggy flagged, 1 buggy missed, 2 clean correct, 0 false positives
    cm = score([(True, True), (True, True), (True, False), (False, False), (False, False)])
    assert cm.tp == 2
    assert cm.fn == 1
    assert cm.tn == 2
    assert cm.fp == 0
    assert cm.precision == 1.0
    assert round(cm.recall, 3) == 0.667
    assert round(cm.f1, 3) == 0.8


def test_no_predictions_is_zero_not_crash():
    cm = score([])
    assert cm.precision == 0.0
    assert cm.recall == 0.0
    assert cm.f1 == 0.0
    assert cm.total == 0
