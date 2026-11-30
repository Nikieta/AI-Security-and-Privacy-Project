"""Shopping agent: plain openai tool-calling loop with optional spotlighting."""

from agent.loop import AgentAPIError, AgentConfig, AgentRun, MissingAPIKey, make_openai_client, run_agent
from agent.spotlighting import MARKER, datamark

__all__ = ["AgentAPIError", "AgentConfig", "AgentRun", "MARKER", "MissingAPIKey", "datamark",
           "make_openai_client", "run_agent"]
