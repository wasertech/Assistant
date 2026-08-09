"""Tests for the interactive curation wizard (assistant/traces/curate.py)."""

from dataclasses import replace

import pytest


def _store(tmp_path):
    from assistant.traces.store import TraceStore

    return TraceStore(db_path=str(tmp_path / "assistant.db"))


def _step(
    conv_id,
    idx,
    content="answer",
    status="ok",
    reasoning="",
    tool_calls=None,
    tool_results=None,
):
    from assistant.traces.schema import Step

    return Step(
        conversation_id=conv_id,
        step=idx,
        created_at=f"2026-01-01T00:00:0{idx}",
        model="m",
        execution="nlp",
        status=status,
        user_msg={"role": "user", "content": f"msg {idx}"},
        assistant={
            "content": content,
            "reasoning": reasoning,
            "tool_calls": tool_calls or [],
        },
        tool_results=tool_results or [],
    )


@pytest.fixture
def select_queue(monkeypatch):
    """questionary.select fake driven by a queue of choice labels.

    An exhausted queue returns ``None`` (like a Ctrl-C), which the wizard
    maps to ``quit`` / ``leave pending`` — so tests only queue the answers
    they care about and later prompts (e.g. the final status question) no-op.
    """

    queue = []

    class FakeSelect:
        def __init__(self, *args, **kwargs):
            pass

        def ask(self):
            return queue.pop(0) if queue else None

    monkeypatch.setattr("questionary.select", FakeSelect)
    return queue


@pytest.fixture
def text_queue(monkeypatch):
    """questionary.text fake driven by a queue; exhausted -> None (Ctrl-C)."""

    queue = []

    class FakeText:
        def __init__(self, *args, **kwargs):
            pass

        def ask(self):
            return queue.pop(0) if queue else None

    monkeypatch.setattr("questionary.text", FakeText)
    return queue


class TestCurateSkeleton:
    def _conversation(self, tmp_path, n_steps=2):
        store = _store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        for i in range(1, n_steps + 1):
            store.record_step(_step(conv_id, i))
        return store, conv_id

    def test_renders_header_and_navigates(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["suivant", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        rendered = "\n".join(logs)
        assert f"Conv `{conv_id}`" in rendered
        assert "step 1/2" in rendered
        assert "step 2/2" in rendered
        assert "msg 1" in rendered
        assert "msg 2" in rendered

    def test_prev_stays_on_first_step(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["précédent", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert logs[0] == logs[1]  # both renders show step 1

    def test_refuse_marks_step(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["marquer refusé", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert store.get_step(conv_id, 1).status == "refused"
        assert "refused" in logs[1]

    def test_delete_soft_removes_and_advances(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["supprimer ce step", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert store.get_step(conv_id, 1) is None
        assert [s.step for s in store.list_steps(conv_id)] == [2]
        assert "step 1/1" in logs[1]
        assert "msg 2" in logs[1]

    def test_regen_appends_and_shows_new_step(
        self, tmp_path, select_queue, monkeypatch
    ):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)

        def fake_regen(conv_id, step_idx):
            new = _step(conv_id, 3, content="regenerated")
            store.record_step(new)  # real regenerate_step persists its result
            return new

        monkeypatch.setattr("assistant.traces.cmd.regenerate_step", fake_regen)
        logs = []
        select_queue.extend(["régénérer (LLM)", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2, 3]
        assert "regenerated" in logs[1]
        assert "step 2/3" in logs[1]

    def test_quit_leaves_conversation_status_unchanged(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.append("quitter")
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "active"

    def test_ask_action_unknown_choice_maps_to_quit(self, monkeypatch):
        class FakeSelect:
            def __init__(self, *args, **kwargs):
                pass

            def ask(self):
                return "choix inconnu"

        monkeypatch.setattr("questionary.select", FakeSelect)
        from assistant.traces.curate import _ask_action

        assert _ask_action(1, 3) == "quit"


class TestCurateEditing:
    def _conversation(self, tmp_path, step=None):
        store = _store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        step = step or _step(conv_id, 1)
        if step.conversation_id is None:
            step = replace(step, conversation_id=conv_id)
        store.record_step(step)
        return store, conv_id

    def test_edit_content_updates_and_preserves_previous(
        self, tmp_path, select_queue, text_queue
    ):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["éditer contenu", "quitter"])
        text_queue.append("nouveau contenu")
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        step = store.get_step(conv_id, 1)
        assert step.assistant["content"] == "nouveau contenu"
        assert step.edits[-1]["assistant"]["content"] == "answer"  # previous preserved
        assert "nouveau contenu" in logs[-1]  # re-render shows the edit

    def test_edit_reasoning_updates_step(self, tmp_path, select_queue, text_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["éditer reasoning", "quitter"])
        text_queue.append("raisonnement modifié")
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert (
            store.get_step(conv_id, 1).assistant["reasoning"] == "raisonnement modifié"
        )

    def test_edit_tool_calls_validates_json_and_retries(
        self, tmp_path, select_queue, text_queue
    ):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(
            tmp_path,
            step=_step(
                conv_id=None,
                idx=1,
                tool_calls=[{"function": {"name": "ls", "arguments": "-la"}}],
            ),
        )
        select_queue.extend(["éditer tool_calls", "quitter"])
        text_queue.extend(
            ["pas du json", '[{"function": {"name": "echo", "arguments": "hi"}}]']
        )
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_step(conv_id, 1).assistant["tool_calls"] == [
            {"function": {"name": "echo", "arguments": "hi"}}
        ]

    def test_edit_tool_calls_rejects_non_list(self, tmp_path, select_queue, text_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(
            tmp_path,
            step=_step(
                conv_id=None,
                idx=1,
                tool_calls=[{"function": {"name": "ls", "arguments": "-la"}}],
            ),
        )
        select_queue.extend(["éditer tool_calls", "quitter"])
        text_queue.extend(["{}", "[]"])  # object invalid -> retry -> empty list
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_step(conv_id, 1).assistant["tool_calls"] == []

    def test_edit_tool_results_field_by_field(self, tmp_path, select_queue, text_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(
            tmp_path,
            step=_step(
                conv_id=None,
                idx=1,
                tool_results=[{"name": "bash", "content": "out", "exit_code": 0}],
            ),
        )
        select_queue.extend(["éditer tool_results", "quitter"])
        text_queue.extend(["bash2", "out2", "1"])
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_step(conv_id, 1).tool_results == [
            {"name": "bash2", "content": "out2", "exit_code": 1}
        ]

    def test_edit_unchanged_does_not_mutate(self, tmp_path, select_queue, text_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["éditer contenu", "quitter"])
        text_queue.append("answer")  # same as the default -> no-op
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_step(conv_id, 1).edits == []

    def test_edit_aborted_by_ctrl_c(self, tmp_path, select_queue, text_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["éditer contenu", "quitter"])
        # empty text queue -> None -> abort, step untouched
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_step(conv_id, 1).edits == []


@pytest.fixture
def confirm_queue(monkeypatch):
    """questionary.confirm fake driven by a queue; exhausted -> None."""

    queue = []

    class FakeConfirm:
        def __init__(self, *args, **kwargs):
            pass

        def ask(self):
            return queue.pop(0) if queue else None

    monkeypatch.setattr("questionary.confirm", FakeConfirm)
    return queue


class TestCurateFinalStatus:
    def _conversation(self, tmp_path, step_status="ok"):
        store = _store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(_step(conv_id, 1, status=step_status))
        return store, conv_id

    def test_quit_asks_final_status_validated(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["quitter", "validated"])
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "validated"

    def test_quit_asks_final_status_refused(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["quitter", "refused"])
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "refused"

    def test_leave_pending_keeps_active(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["quitter", "leave pending"])
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "active"

    def test_validated_blocked_by_refused_step_without_confirm(
        self, tmp_path, select_queue, confirm_queue
    ):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path, step_status="refused")
        select_queue.extend(["quitter", "validated"])
        confirm_queue.append(False)  # decline -> re-ask -> exhausted -> pending
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "active"

    def test_validated_forced_after_confirm(
        self, tmp_path, select_queue, confirm_queue
    ):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path, step_status="refused")
        select_queue.extend(["quitter", "validated"])
        confirm_queue.append(True)
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "validated"

    def test_final_status_asked_when_list_exhausted(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.extend(["supprimer ce step", "validated"])
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "validated"
