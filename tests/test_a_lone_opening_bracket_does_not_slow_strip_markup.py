"""A lone opening bracket does not slow strip_markup (#1904, the strip_markup finding).

strip_markup's last rule was ``<[^>]+>``: every ``<`` a page holds starts a
match that scans to the end of the text and gives up when no ``>`` closes it,
so 160,000 lone ``<`` took about 12 s here (694 ms on the machine that
measured #1904). The class now refuses ``<`` — a tag cannot hold one — so the
match gives up at the next ``<`` instead: about 2 ms on a quiet machine, a
few tens of ms here while ten builds shared this one.
"""

import time


def test_a_lone_opening_bracket_with_no_closer_is_kept_as_text():
    """`a < b` is the sentence the page wrote; no `>` follows, so no rule may
    drop the bracket or the tail after it. Passed on main too — this pins the
    reading the bound test protects."""
    from scrapex.normalize import strip_markup

    assert strip_markup("a < b") == "a < b"


def test_a_lone_bracket_before_a_tag_stops_the_tag_match_at_the_next_bracket():
    """`x <y <z>`: main read `<y <z>` as one tag and answered `x`; the tag
    rule now refuses a `<` inside the match, removes only `<z>`, and answers
    `x <y` — the text the page wrote, because `<y` is not a tag (#1904)."""
    from scrapex.normalize import strip_markup

    assert strip_markup("x <y <z>") == "x <y"


def test_well_formed_tags_are_still_removed():
    """The old rule's ordinary job keeps working after the class narrows."""
    from scrapex.normalize import strip_markup

    assert strip_markup("<p>a</p>") == "a"


def test_an_unclosed_style_still_drops_its_whole_tail():
    """The `<style>` rules run before the tag rule and are untouched by it;
    an unclosed opener must still take the whole tail with it."""
    from scrapex.normalize import strip_markup

    assert strip_markup("<style>p{color:red}<div>tail") == ""


def test_entities_are_still_unescaped_before_the_tags_go():
    """madar returns its description escaped; unescape stays first, so the
    tags the unescape reveals are still stripped."""
    from scrapex.normalize import strip_markup

    assert strip_markup("&lt;b&gt;x&lt;/b&gt;") == "x"


def test_the_newline_separator_still_folds_as_it_did():
    """Page Builder descriptions are stored with separator='\n'; the fold
    after the tag rule is untouched by the narrowed class."""
    from scrapex.normalize import strip_markup

    assert strip_markup("<p>a</p> line\n<b>c</b> line",
                        separator="\n") == "a\nline\nc\nline"


def test_160_000_lone_brackets_strip_within_a_quarter_second():
    """The quadratic bound (#1904): a description of 160,000 lone `<` must not
    hold the parse. The build finishes in about 2 ms on the quiet machine that
    sized this bound, and in 4–55 ms here while ten builds shared it; 0.25 s
    keeps a loaded or slow runner a wide margin, while main took 12.6 s here
    and cannot."""
    from scrapex.normalize import strip_markup

    page = "<" * 160_000
    started = time.perf_counter()
    strip_markup(page)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.25, f"160,000 lone '<' took {elapsed:.3f}s"
