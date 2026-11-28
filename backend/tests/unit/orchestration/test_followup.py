"""Follow-up resolution: deterministic, history-aware, never a fact source."""

from __future__ import annotations

import pytest

from orchestration.followup import (
    MAX_RETRIEVAL_QUERY_CHARS,
    is_followup,
    last_user_question,
    resolve_followup,
)

HISTORY = [
    {"role": "user", "content": "What is the lidar calibration interval?"},
    {"role": "assistant", "content": "Six months [1]."},
]


class TestIsFollowup:
    def test_short_question_is_a_followup(self):
        assert is_followup("And the second one?") is True

    def test_cue_opener_is_a_followup(self):
        assert is_followup("What about the warranty coverage for the sensor module") is True

    def test_standalone_question_is_not_a_followup(self):
        assert (
            is_followup(
                "Which maintenance procedure applies to the lidar array during winter operation?"
            )
            is False
        )

    def test_empty_question_is_not_a_followup(self):
        assert is_followup("   ") is False


class TestResolveFollowup:
    def test_ordinal_step_keeps_previous_procedure_but_named_subject_stands_alone(self):
        previous = [{"role": "user", "content": "Explain the water purification procedure."}]
        assert resolve_followup("How does the second step work?", previous) == (
            "Explain the water purification procedure. How does the second step work?", True
        )
        assert resolve_followup("How does the generator work?", previous) == (
            "How does the generator work?", False
        )

    def test_referential_object_keeps_the_previous_topic(self):
        assert resolve_followup("What causes this?", HISTORY) == (
            "What is the lidar calibration interval? What causes this?", True
        )
        assert resolve_followup("What causes tides?", HISTORY) == ("What causes tides?", False)

    def test_first_turn_is_used_verbatim(self):
        query, resolved = resolve_followup("What is the calibration interval?", [])
        assert query == "What is the calibration interval?"
        assert resolved is False

    @pytest.mark.parametrize("question", ["And the second one?", "What does it mean?", "Explain that in more detail."])
    def test_followup_includes_the_previous_question(self, question):
        query, resolved = resolve_followup(question, HISTORY)
        assert resolved is True
        assert query.startswith("What is the lidar calibration interval?")
        assert query.endswith(question)

    @pytest.mark.parametrize("question", [
        "Which maintenance procedure applies to the lidar array during winter operation?",
        "Explain wind energy.",
        "What is VAWT?",
    ])
    def test_standalone_question_ignores_history(self, question):
        query, resolved = resolve_followup(question, HISTORY)
        assert query == question
        assert resolved is False

    def test_standalone_example_question_keeps_its_new_requested_count(self):
        previous = [{"role": "user", "content": "Explain 3 examples of renewable energy."}]
        question = "Explain 4 examples of renewable energy."
        assert resolve_followup(question, previous) == (question, False)

    def test_identical_question_is_not_duplicated(self):
        query, resolved = resolve_followup("What is the lidar calibration interval?", HISTORY)
        assert preview(query) == "What is the lidar calibration interval?"
        assert resolved is False

    def test_query_length_is_bounded(self):
        long_history = [{"role": "user", "content": "x" * 2000}]
        query, resolved = resolve_followup("and more?", long_history)
        assert resolved is True
        assert len(query) <= MAX_RETRIEVAL_QUERY_CHARS

    def test_history_without_a_user_turn_is_ignored(self):
        query, resolved = resolve_followup("and more?", [{"role": "assistant", "content": "text"}])
        assert query == "and more?"
        assert resolved is False


class TestLastUserQuestion:
    def test_skips_assistant_turns(self):
        assert last_user_question(HISTORY) == "What is the lidar calibration interval?"

    def test_empty_history(self):
        assert last_user_question([]) == ""

    def test_accepts_objects_with_role_and_content(self):
        class Turn:
            def __init__(self, role, content):
                self.role = role
                self.content = content

        assert last_user_question([Turn("user", "hello")]) == "hello"


def preview(text: str) -> str:
    return " ".join(text.split())
