from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    llm_backend: str = "auto"  # auto | api | cli | none.  auto = API key if set, else the native `claude` CLI, else no LLM
    claude_cli_path: str = ""  # override; default: discover `claude` on PATH
    agent_model: str = "claude-sonnet-5-5"
    fast_model: str = "claude-haiku-5-5"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    data_dir: Path = Path("./data")
    store_dir: Path = Path("./.store")
    cors_origins: str = "http://localhost:5173"

    min_score: float = 0.45  # retrieval floor, calibrated by eval/calibrate_confidence.py (was 0.35; 0.50 breaks multi-part retrieval); override with MIN_SCORE
    router_min_conf: float = 0.55
    max_tool_iters: int = 4  # agent<->tools rounds AND total tool executions per turn
    max_turn_seconds: float = 150.0  # wall-clock budget for one turn
    llm_timeout_s: float = 30.0  # API call timeout
    cli_timeout_s: float = 120.0  # one `claude -p` call (spawn + model)
    history_messages: int = 8  # prior messages sent to the model (sliding window)
    evidence_chars: int = 6000  # evidence budget in the prompt


settings = Settings()
settings.store_dir.mkdir(parents=True, exist_ok=True)
