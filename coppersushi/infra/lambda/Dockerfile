FROM ghcr.io/prefix-dev/pixi:0.77.1-noble AS dependencies
WORKDIR /opt/webapp
COPY pyproject.toml pixi.lock ./

# The publisher receives only prepared catalog inputs, never solved networks or OPF figures.
FROM dependencies AS publisher-source
RUN pixi install --locked -e publisher --skip coppersushi
COPY . .
RUN pixi install --locked -e publisher

FROM publisher-source AS publisher-environment
RUN chmod -R a+rX coppersushi/data
RUN rm -rf coppersushi/networks assets coppersushi/frontend .pixi/envs/default
RUN .pixi/envs/publisher/bin/python -m compileall -q coppersushi

FROM ubuntu:24.04 AS market-collector
WORKDIR /opt/webapp
COPY --from=publisher-source /opt/webapp/.pixi/envs/publisher /opt/webapp/.pixi/envs/publisher
COPY coppersushi/__init__.py coppersushi/__init__.py
COPY coppersushi/pipelines coppersushi/pipelines
ENV PATH="/opt/webapp/.pixi/envs/publisher/bin:${PATH}"
# Verify imports inside the slim image. CI depends on this marker to build the check.
RUN <<'SH'
set -eu
python - <<'PYTHON'
from coppersushi.pipelines.market_data.data_sources.market_collection_handler import handler
from coppersushi.pipelines.market_data.data_sources.market_incident_handler import notify
from coppersushi.pipelines.market_data.data_sources.observatory import create_pipeline
PYTHON
touch /tmp/collector-import-verified
SH
ENTRYPOINT ["/opt/webapp/.pixi/envs/publisher/bin/python", "-m", "awslambdaric"]
CMD ["coppersushi.pipelines.market_data.data_sources.market_collection_handler.handler"]
USER 1000

FROM publisher-source AS publisher-check
COPY --from=market-collector /tmp/collector-import-verified /tmp/collector-import-verified
RUN .pixi/envs/publisher/bin/python -c "import sys; import awslambdaric; from coppersushi.pipelines.cnec.handler import handler; assert not {'flask','dash','plotly'} & sys.modules.keys()"

FROM ubuntu:24.04 AS publisher
WORKDIR /opt/webapp
COPY --from=publisher-environment /opt/webapp /opt/webapp
ENV PATH="/opt/webapp/.pixi/envs/publisher/bin:${PATH}" \
    COPPERSUSHI_DATA_DIR=/tmp/coppersushi/data \
    MPLCONFIGDIR=/tmp/matplotlib
ENTRYPOINT ["/opt/webapp/.pixi/envs/publisher/bin/python", "-m", "awslambdaric"]
CMD ["coppersushi.pipelines.cnec.handler.handler"]
USER 1000
RUN COPPERSUSHI_DATA_DIR=/opt/webapp/coppersushi/data .pixi/envs/publisher/bin/python -c "from coppersushi.pipelines.preparation.data_sources.runtime_data import check_sources; from coppersushi.pipelines.grid.data_sources.zone_shapes import load; check_sources(); load()"
