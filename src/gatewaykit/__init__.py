"""Gateway Field Kit: a deployment kit for an enterprise AI gateway
rollout. Simulated providers and simulated customers, deterministic and
local. No real provider API keys, no live model calls, anywhere."""

from gatewaykit.config import load_config, load_gateway
from gatewaykit.gateway import Gateway, GatewayResponse

__all__ = ["Gateway", "GatewayResponse", "load_config", "load_gateway"]
