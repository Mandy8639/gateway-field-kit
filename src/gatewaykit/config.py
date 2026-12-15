"""Load the committed gateway configuration: simulated providers, the
logical model map, simulated customers and their virtual keys, and the
deployment runbook. Everything the gateway does is driven by this file,
so a field deployment is a config change, not a code change."""

import json
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[2] / "data" / "config.json"


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text())


def load_gateway():
    from gatewaykit.gateway import Gateway

    return Gateway(load_config())
