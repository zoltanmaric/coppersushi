import json

import pandas as pd
from pandera.typing import DataFrame
from coppersushi.pipelines.data_model.jao import ActiveConstraints
from coppersushi.pipelines.data_model.market import DayAheadPrices

from coppersushi import REPO
from coppersushi.pipelines.cnec import interval as cnec_market
from coppersushi.pipelines.jao import elements as cnecs
from coppersushi.pipelines.cnec import prices as market
from coppersushi.pipelines.data_model.market import ElectricityMapsPriceResponse

FIXTURE = REPO / 'coppersushi/pipelines/jao/testdata/synthetic-jao' / "active-fb-day.json"


def active_rows() -> list[dict]:
    return json.loads(FIXTURE.read_text())["data"]


PRICE_FIXTURE = REPO / 'coppersushi/pipelines/cnec/testdata/synthetic-electricity-maps' / "day-ahead-prices-day.json"


def price_payloads() -> list[ElectricityMapsPriceResponse]:
    return [ElectricityMapsPriceResponse.model_validate_json(PRICE_FIXTURE.read_text())]


def inputs() -> tuple[DataFrame[ActiveConstraints], DataFrame[DayAheadPrices]]:
    rows = active_rows()
    return (
        cnecs.active_constraints(rows),
        market.day_ahead_prices(price_payloads()),
    )


def test_an_interval_with_no_binding_row_still_has_its_published_prices() -> None:
    constraints, prices = inputs()
    view = cnec_market.snapshot(constraints, prices, pd.Timestamp("2024-08-28T23:00:00Z"))
    assert view.constraints.empty
    assert view.prices.set_index("zone").price.to_dict() == {"AT": 41.0}
