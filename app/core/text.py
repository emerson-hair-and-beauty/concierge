"""Word-for-word checks: are these words really in that text?

The harness checks that a fact or a label quotes the guest's own words. The
evidence reader checks that a finding quotes the blog post. Both use these
functions, so a quote passes or fails the same way everywhere.
"""


def plain(text: str) -> str:
    """Text for a word-for-word check: lower case, straight quotes, single spaces."""
    for curly, straight in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"')):
        text = text.replace(curly, straight)
    return " ".join(text.lower().split())


def words(quote: str) -> str:
    """The words of a quote, without the punctuation that a model adds at its ends."""
    return plain(quote).strip(" .,!?;:'\"")


def quote_in(quote: str, text: str) -> bool:
    """True when the quote is in the text, word for word."""
    return bool(words(quote)) and words(quote) in plain(text)
