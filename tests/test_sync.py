from kb.sync import plan_delta
from scraper.chunk import Chunk


def ch(aid, i, text):
    return Chunk(article_id=int(aid), url=f"u{aid}", title="t", section="s", index=i, text=text)


def remote_of(aid, chunks, prefix="doc"):
    return {aid: {c.sha256: [f"{prefix}-{aid}-{c.index}"] for c in chunks}}


def test_new_article_is_added():
    local = {"1": ("a", [ch(1, 0, "x"), ch(1, 1, "y")])}
    d = plan_delta(local, {}, {"1"})
    assert d.status == {"1": "added"} and len(d.uploads) == 2 and not d.deletes


def test_identical_article_is_skipped():
    chunks = [ch(1, 0, "x"), ch(1, 1, "y")]
    d = plan_delta({"1": ("a", chunks)}, remote_of("1", chunks), {"1"})
    assert d.status == {"1": "skipped"} and not d.uploads and not d.deletes


def test_one_changed_chunk_replaces_only_that_chunk():
    old = [ch(1, 0, "x"), ch(1, 1, "y"), ch(1, 2, "z")]
    new = [old[0], ch(1, 1, "y2"), old[2]]
    d = plan_delta({"1": ("a", new)}, remote_of("1", old), {"1"})
    assert d.status == {"1": "updated"}
    assert [c.text for _, c in d.uploads] == ["y2"]
    assert d.deletes == ["doc-1-1"]


def test_article_removed_from_zendesk_is_deleted():
    chunks = [ch(2, 0, "gone")]
    d = plan_delta({}, remote_of("2", chunks), live_ids=set())
    assert d.status == {"2": "deleted"} and d.deletes == ["doc-2-0"]


def test_article_not_scraped_but_still_live_is_kept():
    chunks = [ch(3, 0, "still here")]
    d = plan_delta({}, remote_of("3", chunks), live_ids={"3"})
    assert d.status == {"3": "kept"} and not d.deletes


def test_legacy_docs_without_chunk_sha_are_replaced():
    local = {"1": ("a", [ch(1, 0, "x")])}
    remote = {"1": {"": ["legacy-1", "legacy-2"]}}
    d = plan_delta(local, remote, {"1"})
    assert d.status == {"1": "updated"} and len(d.uploads) == 1 and d.deletes == ["legacy-1", "legacy-2"]


def test_duplicate_documents_are_cleaned_up():
    c = ch(1, 0, "x")
    d = plan_delta({"1": ("a", [c])}, {"1": {c.sha256: ["d1", "d2"]}}, {"1"})
    assert d.deletes == ["d2"] and not d.uploads
