from scraper.convert import html_to_markdown


def test_adjacent_bold_merges_with_space():
    md = html_to_markdown("<p>Go to <strong>Subscription</strong> <strong>Plan</strong> now</p>")
    assert "**Subscription Plan**" in md


def test_nbsp_at_tag_edge_keeps_space():
    md = html_to_markdown("<p>choose <em>Periodic direct access\xa0</em>or sync</p>")
    assert "*Periodic direct access* or" in md


def test_bold_heading_not_merged_with_next_paragraph():
    md = html_to_markdown("<h3><strong>IMPORTANT NOTE:</strong></h3><p><strong>Version 1.1</strong> changed</p>")
    assert "### IMPORTANT NOTE:\n" in md
    assert not any(l.startswith("#") and "**" in l for l in md.splitlines())


def test_colspan_header_is_padded():
    md = html_to_markdown(
        "<table><tr><td colspan='2'>USA</td></tr><tr><td>Atlanta</td><td>Miami</td></tr></table>")
    rows = [l for l in md.splitlines() if l.startswith("|")]
    assert len({r.count("|") for r in rows}) == 1
    assert "Miami" in md


def test_related_articles_removed_but_next_section_kept():
    md = html_to_markdown(
        "<h2>Setup</h2><p>Do it.</p><h2>Related Articles</h2><ul><li><a href='/x'>X</a></li></ul>"
        "<h3>That's all!</h3><p>Email support@optisigns.com</p>")
    assert "Related Articles" not in md and "[X]" not in md
    assert "That's all!" in md and "support@optisigns.com" in md


def test_angle_brackets_escaped_outside_code():
    md = html_to_markdown("<p>use {{apiKeystore.&lt;&lt;key&gt;&gt;}}</p><pre><code>&lt;tag&gt;</code></pre>")
    assert r"\<\<key>>" in md
    assert "<tag>" in md  # code untouched


def test_relative_links_become_absolute_and_anchors_map_to_headings():
    md = html_to_markdown(
        '<ul><li><a href="#Need">Need</a></li></ul><p><a name="Need"></a></p><h2>What You\'ll Need</h2>'
        '<p><a href="/hc/en-us/articles/1">guide</a></p>')
    assert "(#what-youll-need)" in md
    assert "(https://support.optisigns.com/hc/en-us/articles/1)" in md


def test_code_block_preserved_exactly():
    code = "curl -s https://x  |  sh\n    indented_line"
    md = html_to_markdown(f"<pre><code>{code}</code></pre>")
    assert f"```\n{code}\n```" in md
