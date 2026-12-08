from pytest import MonkeyPatch
from pathlib import Path
import json

import geopandas as gpd
import pandas as pd
import pytest

from coppersushi import REPO
from coppersushi.pipelines.grid import bidding_zones
from coppersushi.pipelines.grid.data_sources import zone_shapes


def test_bundled_outlines_preserve_the_same_zone_polygons(tmp_path: Path) -> None:
    features = json.loads((REPO / 'coppersushi/pipelines/grid/testdata/bidding-zones/zone-shapes.geojson').read_text())['features']
    source = gpd.GeoDataFrame.from_features(features, crs='EPSG:4326')
    expected = bidding_zones.core_zone_shapes(source, ('AT', 'BE', 'DE'))
    path = tmp_path / 'zones.geojson'
    zone_shapes.write(expected, path)
    actual = zone_shapes.read(path)
    pd.testing.assert_frame_equal(actual, expected)
    assert actual[actual.zone.eq('DE')].geometry.iloc[0].bounds == (5.7, 49.4, 15.0, 55.0)


def test_missing_bundle_requires_setup_without_loading_network(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(zone_shapes, "BUNDLE", tmp_path / "missing.geojson")
    monkeypatch.setattr(zone_shapes.networks, "load",
                        lambda *_: pytest.fail("Page requests must not load the solved network"))
    with pytest.raises(FileNotFoundError, match="pixi run --locked build-zone-shapes"):
        zone_shapes.load()
