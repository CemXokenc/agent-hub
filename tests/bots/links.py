"""Helper for tests that are about the text of a reply, not about its links."""

import re

_MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\(https://raider\.io/[^)]*\)")
_HTML_LINK = re.compile(r'<a href="https://raider\.io/[^"]*">(.*?)</a>')


def plain(text: str) -> str:
    """The text with every raider.io link replaced by the words it is on."""
    return _HTML_LINK.sub(r"\1", _MARKDOWN_LINK.sub(r"\1", text))
