"""Build one PDF link for Firefox phrase search and Chrome text fragments."""

import argparse
from urllib.parse import quote, urldefrag, urlsplit


def pdf_highlight_url(url: str, page: int, passage: str) -> str:
    """Link to a contiguous passage on a one-based PDF page."""
    base = urldefrag(url).url
    parts = urlsplit(base)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
    ):
        raise ValueError("Use a direct HTTP(S) PDF URL without credentials")
    if page < 1:
        raise ValueError("Page numbers start at 1")
    if not passage.strip() or '"' in passage:
        raise ValueError("Select a nonempty passage without straight double quotes")

    phrase = quote(" ".join(passage.split()), safe="").replace("-", "%2D")
    return f"{base}#page={page}&phrase=true&search={phrase}:~:text={phrase}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("page", type=int)
    parser.add_argument("passage")
    args = parser.parse_args()
    try:
        print(pdf_highlight_url(args.url, args.page, args.passage))
    except ValueError as error:
        parser.error(str(error))
