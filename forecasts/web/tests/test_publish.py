"""Public entry points keep reading one complete historical edition."""
import gzip
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import pytest

from forecasts.web import publish


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.urls.extend(value for key, value in attrs if value is not None and key in {"href", "src"})


def test_interrupted_publish_preserves_reader_assets(tmp_path: Path) -> None:
    objects: dict[str, str] = {}
    entry = "site/forecasts/index.html"
    template = Path(publish.__file__).with_name("index.html")
    links = Links()
    links.feed(template.read_text())
    local = [url for url in links.urls if not url.startswith(("#", "https:"))]

    def export(run: Path, site: Path) -> Path:
        site.mkdir()
        index = site / "index.html"
        index.write_bytes(template.read_bytes())
        for url in local:
            asset = site / url.split("?")[0]
            asset.parent.mkdir(exist_ok=True, parents=True)
            asset.write_text(run.name)
        return index

    def put(*, Key: str, Body: bytes, **kwargs: object) -> None:
        if Key == entry and Key in objects:
            raise OSError("interrupted")
        objects[Key] = gzip.decompress(Body).decode()

    with (patch.object(publish, "export", export), patch.object(publish, "publish_current_graphs") as graphs,
          patch.object(publish.boto3, "client") as client):
        client.return_value.put_object.side_effect = put
        with patch.object(publish, "uuid4") as release:
            release.return_value.hex = "stable"
            publish.publish(tmp_path / "first", "website")
            publish.stage(tmp_path / "first", tmp_path / "site")
        for key, body in objects.items():
            assert (tmp_path / key).read_text() == body
        with pytest.raises(OSError, match="interrupted"):
            publish.publish(tmp_path / "second", "website")

    graphs.assert_called()
    assert '<template id="current-forecast-graphs">' not in objects[entry]
    assert 'graph/current.html' in objects[entry]
    published = Links()
    published.feed(objects[entry])
    for original, url in zip(links.urls, published.urls, strict=True):
        if original in local:
            assert url.endswith("/" + original)
            assert objects["site/forecasts/" + url.split("?")[0]] == "first"
        else:
            assert url == original
