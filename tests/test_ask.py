from types import SimpleNamespace as NS

from ask import extract_sources


def _chunk(title, section, url):
    meta = [NS(key="title", string_value=title), NS(key="section", string_value=section),
            NS(key="url", string_value=url)]
    return NS(retrieved_context=NS(custom_metadata=meta, title=title, uri=url))


def _resp(chunks):
    return NS(candidates=[NS(grounding_metadata=NS(grounding_chunks=chunks))])


def test_sources_grouped_per_article_in_rank_order():
    yt = "https://support.optisigns.com/hc/en-us/articles/1-YouTube"
    dash = "https://support.optisigns.com/hc/en-us/articles/2-Dashboard"
    resp = _resp([_chunk("YouTube", "Creating", yt), _chunk("Dashboard", "Setup", dash),
                  _chunk("YouTube", "Deploying", yt), _chunk("YouTube", "Creating", yt)])
    assert extract_sources(resp) == [("YouTube", ["Creating", "Deploying"], yt), ("Dashboard", ["Setup"], dash)]


def test_no_retrieval_means_no_sources():
    assert extract_sources(_resp([])) == []
    assert extract_sources(NS(candidates=[NS(grounding_metadata=None)])) == []
    assert extract_sources(NS(candidates=[])) == []
