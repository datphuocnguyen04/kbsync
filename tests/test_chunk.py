from scraper.chunk import MAX_WORDS, chunk_article

FRONT = "---\ntitle: T\narticle_id: 1\nurl: https://support.optisigns.com/hc/en-us/articles/1-T\n---\n\n# T\n\nArticle URL: https://support.optisigns.com/hc/en-us/articles/1-T\n\n"


def words(n, w="word"):
    return " ".join([w] * n)


def test_every_chunk_is_citable_and_bounded():
    body = "\n\n".join(f"## S{i}\n\n{words(120)}\n\n{words(150)}" for i in range(4))
    chunks = chunk_article(FRONT + body)
    assert len(chunks) >= 4
    for c in chunks:
        assert c.text.count("Article URL: ") == 1
        assert len(c.text.split("\n\n", 1)[1].split()) <= MAX_WORDS


def test_small_sections_are_merged():
    chunks = chunk_article(FRONT + "## A\n\nshort intro\n\n## B\n\n" + words(100))
    assert len(chunks) == 1 and "short intro" in chunks[0].text


def test_code_fence_and_table_never_split():
    code = "```\n" + "\n".join(words(10, "x") for _ in range(40)) + "\n```"
    table = "| a | b |\n| --- | --- |\n" + "\n".join(f"| {words(5)} | {words(5)} |" for _ in range(40))
    chunks = chunk_article(FRONT + "## Code\n\n" + code + "\n\n## Table\n\n" + table)
    for c in chunks:
        assert c.text.count("```") % 2 == 0
        rows = [l for l in c.text.splitlines() if l.startswith("|")]
        if rows:
            assert rows[1].startswith("| ---")  # header repeated in every table piece


def test_chunk_hash_is_deterministic():
    a = chunk_article(FRONT + "## A\n\n" + words(80))
    b = chunk_article(FRONT + "## A\n\n" + words(80))
    assert [c.sha256 for c in a] == [c.sha256 for c in b]
