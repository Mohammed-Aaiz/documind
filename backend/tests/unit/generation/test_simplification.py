"""Simplification checks preserve the direction of source relationships."""

import json

import pytest

from generation.simplification import check_simplification


@pytest.mark.parametrize(("rewrite", "status"), [
    ("The inlet feeds the outlet.", "rejected"),
    ("The outlet feeds into the inlet.", "checked"),
])
def test_simplification_keeps_the_subject_and_object_in_their_original_roles(rewrite, status):
    units = [{"kind": "source_span", "source": 1, "text": "The outlet feeds the inlet."}]

    result = check_simplification(json.dumps({"1": rewrite}), units)

    assert result.status == status
    if status == "checked":
        assert rewrite in result.answer
    else:
        assert not result.answer


@pytest.mark.parametrize(("rewrite", "status"), [
    ("The pump increases pressure and reduces temperature.", "rejected"),
    ("The pump greatly increases pressure and reduces temperature.", "rejected"),
    ("The pump reduces pressure and increases temperature slightly.", "rejected"),
    ("The pump reduces pressure and increases the temperature.", "checked"),
])
def test_simplification_preserves_direction_and_degree(rewrite, status):
    units = [{"kind": "source_span", "source": 1,
              "text": "The pump reduces pressure and increases temperature."}]

    result = check_simplification(json.dumps({"1": rewrite}), units)

    assert result.status == status
    if status == "checked":
        assert rewrite in result.answer
    else:
        assert not result.answer
