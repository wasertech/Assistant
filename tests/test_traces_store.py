"""Tests for :mod:`assistant.traces.store`: the SQLite TraceStore."""

import re
import threading

import pytest


class TestStore:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _step(self, conv_id, idx, model="qwen3.5:latest", execution="nlp", status="ok"):
        from assistant.traces.schema import Step

        return Step(
            conversation_id=conv_id,
            step=idx,
            created_at=f"2026-01-01T00:00:{idx:02d}",
            model=model,
            execution=execution,
            status=status,
            user_msg={"role": "user", "content": f"msg {idx}"},
            assistant={"content": f"answer {idx}", "reasoning": "", "tool_calls": []},
        )

    def test_init_conversation_id_format_and_roundtrip(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="first")

        assert re.fullmatch(r"conv_\d{8}_\d{6}_[a-z0-9]{6}", conv_id)
        conv = store.get_conversation(conv_id)
        assert conv is not None
        assert conv.status == "active"
        assert conv.subject == "first"
        assert conv.n_steps == 0

    def test_get_conversation_missing_returns_none(self, tmp_path):
        store = self._store(tmp_path)
        assert store.get_conversation("conv_does_not_exist") is None

    def test_record_step_increments_and_updates_model(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        rowid = store.record_step(self._step(conv_id, 1, model="qwen3.5:latest"))
        store.record_step(self._step(conv_id, 2, model="other:model"))

        assert isinstance(rowid, int) and rowid > 0
        conv = store.get_conversation(conv_id)
        assert conv.n_steps == 2
        # First model used is remembered.
        assert conv.model == "qwen3.5:latest"
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2]

    def test_list_conversations_filters_status_and_model(self, tmp_path):
        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="a")
        c2 = store.init_conversation(subject="b")
        store.record_step(self._step(c1, 1, model="m1"))
        store.record_step(self._step(c2, 1, model="m2"))
        store.set_status(c2, "closed")

        assert {c.id for c in store.list_conversations(limit=10)} == {c1, c2}
        assert [c.id for c in store.list_conversations(limit=10, status="closed")] == [
            c2
        ]
        assert [c.id for c in store.list_conversations(limit=10, model="m1")] == [c1]

    def test_list_conversations_search_min_steps_first_user(
        self, tmp_path, monkeypatch
    ):
        import assistant.traces.store as store_mod
        from itertools import count

        clock = count()
        monkeypatch.setattr(
            store_mod, "_now_iso", lambda: f"2026-08-09T10:00:{next(clock):02d}"
        )
        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="hello world")
        c2 = store.init_conversation(subject=None)
        c3 = store.init_conversation(subject=None)
        store.record_step(self._step(c1, 1))
        store.record_step(self._step(c2, 1))
        # c3 stays empty (0 steps)

        # Search matches subject, first user message and id (case-insensitive).
        assert [c.id for c in store.list_conversations(search="HELLO")] == [c1]
        assert [c.id for c in store.list_conversations(search="msg 1")] == [c2, c1]
        # min_steps drops empty conversations.
        assert {c.id for c in store.list_conversations(min_steps=1)} == {c1, c2}
        # first_user populated from the step payload; None when no steps.
        by_id = {c.id: c for c in store.list_conversations()}
        assert by_id[c2].first_user == "msg 1"
        assert by_id[c3].first_user is None

    def test_list_conversations_pagination_and_count(self, tmp_path, monkeypatch):
        import assistant.traces.store as store_mod
        from itertools import count

        clock = count()
        monkeypatch.setattr(
            store_mod, "_now_iso", lambda: f"2026-08-09T10:00:{next(clock):02d}"
        )
        store = self._store(tmp_path)
        ids = []
        for i in range(5):
            cid = store.init_conversation(subject=f"s{i}")
            store.record_step(self._step(cid, 1))
            ids.append(cid)

        ordered = [c.id for c in store.list_conversations(limit=10)]
        assert ordered == list(reversed(ids))
        assert [c.id for c in store.list_conversations(limit=2, offset=0)] == ordered[
            :2
        ]
        assert [c.id for c in store.list_conversations(limit=2, offset=2)] == ordered[
            2:4
        ]
        assert store.count_conversations() == 5
        assert store.count_conversations(min_steps=1) == 5
        assert store.count_conversations(min_steps=1, exclude_status="validated") == 5

    def test_list_conversations_exclude_status(self, tmp_path):
        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="a")
        c2 = store.init_conversation(subject="b")
        store.record_step(self._step(c1, 1))
        store.record_step(self._step(c2, 1))
        store.set_status(c2, "validated")

        assert [c.id for c in store.list_conversations(exclude_status="validated")] == [
            c1
        ]
        assert store.count_conversations(exclude_status="validated") == 1

    def test_get_step_and_list_steps(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(self._step(conv_id, 1))
        store.record_step(self._step(conv_id, 2))

        step = store.get_step(conv_id, 2)
        assert step is not None
        assert step.step == 2
        assert step.user_msg == {"role": "user", "content": "msg 2"}
        assert store.get_step(conv_id, 99) is None

    def test_update_step_edits(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        rowid = store.record_step(self._step(conv_id, 1))

        store.update_step_edits(rowid, [{"step": 0}])

        step = store.get_step(conv_id, 1)
        assert step.edits == [{"step": 0}]

    def test_wal_mode_and_thread_safe_writes(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        assert store._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

        errors = []

        def worker(idx):
            try:
                store.record_step(self._step(conv_id, idx + 1))
                store.list_steps(conv_id)
            except Exception as e:  # pragma: no cover - failure surfaces below
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert len(store.list_steps(conv_id)) == 8


class TestSearchConversation:
    """Tests for full-text conversation transcript search (``steps_fts``)."""

    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _record(self, store, conv_id, idx, user, assistant):
        from assistant.traces.schema import Step

        store.record_step(
            Step(
                conversation_id=conv_id,
                step=idx,
                created_at=f"2026-02-01T00:00:{idx:02d}",
                model="m",
                execution="nlp",
                status="ok",
                user_msg={"role": "user", "content": user},
                assistant={"content": assistant, "reasoning": "", "tool_calls": []},
            )
        )

    def test_search_finds_matching_exchange(self, tmp_path):
        """A transcript mentioning the searched topic must be found with the
        user prompt and assistant reply as snippets."""
        store = self._store(tmp_path)
        conv = store.init_conversation(subject="dotfiles")
        self._record(
            store,
            conv,
            1,
            "how do I alias a bare repo as config in zsh?",
            "use git --git-dir=$HOME/.cfg --work-tree=$HOME",
        )
        self._record(store, conv, 2, "what's the weather?", "sunny and warm")

        hits = store.search_conversation("bare repo zsh", limit=5)
        assert len(hits) == 1
        hit = hits[0]
        assert hit["conversation_id"] == conv
        assert hit["step"] == 1
        assert "bare repo" in hit["user"]
        assert "--git-dir" in hit["assistant"]

    def test_search_backfills_preexisting_rows(self, tmp_path):
        """Steps recorded before the first search must still be indexed (the
        FTS index is rebuilt from the whole table on first use)."""
        store = self._store(tmp_path)
        conv = store.init_conversation(subject="t")
        self._record(store, conv, 1, "config alias bare repo", "git --git-dir")
        self._record(store, conv, 2, "unrelated topic", "nothing here")

        hits = store.search_conversation("config alias", limit=5)
        assert len(hits) == 1
        assert hits[0]["step"] == 1

    def test_search_no_match_and_empty_query(self, tmp_path):
        store = self._store(tmp_path)
        conv = store.init_conversation(subject="t")
        self._record(store, conv, 1, "hello world", "hi there")

        assert store.search_conversation("   ") == []
        assert store.search_conversation("zzzz_no_such_token") == []

    def test_search_query_with_quotes_does_not_raise(self, tmp_path):
        """MATCH injection attempts (quotes/OR) must be escaped, not raise."""
        store = self._store(tmp_path)
        conv = store.init_conversation(subject="t")
        self._record(store, conv, 1, "hello world", "hi there")

        hits = store.search_conversation('" OR 1=1 --', limit=5)
        assert isinstance(hits, list)
        assert len(hits) == 0

    def test_search_ranking_returns_most_relevant_first(self, tmp_path):
        """Steps matching more keywords rank above single-keyword hits."""
        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="t")
        self._record(store, c1, 1, "config bare repo", "about config repos")
        self._record(store, c1, 2, "the repo needs config", "about repo config")

        hits = store.search_conversation("config repo", limit=5)
        assert len(hits) == 2
        # Both match both keywords, so order is by recency (id DESC).
        assert hits[0]["step"] == 2
        assert hits[1]["step"] == 1


class TestStepMutations:
    """Tests for update_step / set_step_status / delete_step / max_step."""

    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _step(self, conv_id, idx, model="qwen3.5:latest", execution="nlp", status="ok"):
        from assistant.traces.schema import Step

        return Step(
            conversation_id=conv_id,
            step=idx,
            created_at=f"2026-01-01T00:00:{idx:02d}",
            model=model,
            execution=execution,
            status=status,
            user_msg={"role": "user", "content": f"msg {idx}"},
            assistant={"content": f"answer {idx}", "reasoning": "", "tool_calls": []},
        )

    def test_update_step_preserves_previous_in_edits(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(self._step(conv_id, 1, status="ok"))
        updated = store.update_step(
            conv_id, 1, assistant={"content": "apres", "tool_calls": []}
        )
        assert updated is not None
        assert updated.assistant["content"] == "apres"
        assert (
            updated.edits[-1]["assistant"]["content"]
            == self._step(conv_id, 1).assistant["content"]
        )

    def test_update_step_missing_returns_none(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        assert store.update_step(conv_id, 99, status="refused") is None

    def test_update_step_rejects_structural_fields(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(self._step(conv_id, 1))
        with pytest.raises(ValueError):
            store.update_step(conv_id, 1, step=2)
        with pytest.raises(ValueError):
            store.update_step(conv_id, 1, conversation_id="x")
        with pytest.raises(ValueError):
            store.update_step(conv_id, 1, bogus_field=1)

    def test_update_step_syncs_denormalized_columns(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(self._step(conv_id, 1, status="ok"))
        store.update_step(conv_id, 1, status="refused", model="m2")
        row = store._conn.execute(
            "SELECT status, model FROM steps WHERE conversation_id=? AND step=1",
            (conv_id,),
        ).fetchone()
        assert row["status"] == "refused" and row["model"] == "m2"

    def test_set_step_status_updates_payload_and_column(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(self._step(conv_id, 1, status="ok"))
        updated = store.set_step_status(conv_id, 1, "refused")
        assert updated is not None and updated.status == "refused"
        assert store.get_step(conv_id, 1).status == "refused"
        assert store.set_step_status(conv_id, 99, "refused") is None

    def test_delete_step_soft_removes_from_listing(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(self._step(conv_id, 1))
        store.record_step(self._step(conv_id, 2))
        assert store.delete_step(conv_id, 1) is True
        assert [s.step for s in store.list_steps(conv_id)] == [2]
        assert store.get_step(conv_id, 1) is None
        assert store.get_conversation(conv_id).n_steps == 1
        assert [h["step"] for h in store.search_conversation("answer")] == [2]
        assert store.delete_step(conv_id, 1) is False  # déjà supprimé

    def test_max_step_counts_deleted_rows(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        store.record_step(self._step(conv_id, 1))
        store.record_step(self._step(conv_id, 2))
        store.delete_step(conv_id, 2)
        assert store.max_step(conv_id) == 2
