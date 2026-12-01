"""The replay uses a single configuration with an explicit input path."""
from omegaconf.resolvers import oc

CONFIG_LOADER_ARGS = {
    'base_env': 'base',
    'default_run_env': 'base',
    'custom_resolvers': {'oc.env': oc.env},
}
