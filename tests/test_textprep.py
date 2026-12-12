from speaker.textprep import clean_markdown, split_sentences


def test_strips_emphasis_headings_code_and_bullets():
    md = "# Title\n\n**Bold** and *it* and `code`.\n- one\n- two\n1. three"
    assert clean_markdown(md) == "Title.\n\nBold and it and code.\none.\ntwo.\nthree."


def test_links_keep_label_only():
    assert clean_markdown("See [the docs](https://x.y/z).") == "See the docs."


def test_code_fence_dropped():
    assert clean_markdown("Before.\n```py\nx = 1\n```\nAfter.") == "Before.\nAfter."


def test_only_symbols_cleans_to_empty():
    assert clean_markdown("```\n```\n---\n**") == ""


def test_split_sentences():
    assert split_sentences("Hi there. How are you? Fine!\nNext line") == [
        "Hi there.",
        "How are you?",
        "Fine!",
        "Next line",
    ]


def test_split_keeps_decimals_and_eg():
    assert split_sentences("It costs 3.5 dollars, e.g. cheap.") == [
        "It costs 3.5 dollars, e.g. cheap."
    ]


def test_long_sentence_is_chunked():
    parts = split_sentences("word " * 120)
    assert all(len(p) <= 300 for p in parts) and len(parts) >= 2
