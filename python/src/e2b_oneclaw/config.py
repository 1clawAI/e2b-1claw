"""Where the starter finds its settings: the environment, then a .env file in the working directory.

  E2B_API_KEY               from https://e2b.dev/dashboard
  ONECLAW_API_KEY           a 1Claw user API key (1ck_...), or leave it out to use a `1claw login` session
  ONECLAW_PARENT_AGENT_ID   written by `e2b-oneclaw-setup`
  ONECLAW_VAULT_ID          written by `e2b-oneclaw-setup`
  ONECLAW_BILLING           `token` when setup used --token-billing: 1Claw pays the model provider, no key in the vault

The .env is looked for in the working directory, then one level up, so a single .env at the repository root serves
both python/ and typescript/.
"""
from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

API = "https://api.1claw.co"
SHROUD = "https://shroud.1claw.co"
CLI_CONFIG = Path.home() / ".config/1claw/config.json"


class ConfigError(RuntimeError):
    pass


def load_dotenv(path: str | os.PathLike = ".env") -> None:
    """Read KEY=value lines into os.environ, without overriding what is already set."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def cli_session_token() -> str | None:
    """The token `npx @1claw/cli login` stores, if it is still valid for a few minutes."""
    try:
        token = json.loads(CLI_CONFIG.read_text())["auth"]["token"]
        exp = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["exp"]
    except (OSError, KeyError, ValueError, IndexError):
        return None
    return token if exp > time.time() + 120 else None


@dataclass
class Settings:
    e2b_api_key: str
    oneclaw_api_key: str | None
    oneclaw_token: str | None
    parent_agent_id: str | None
    vault_id: str | None
    token_billing: bool = False

    @classmethod
    def from_env(cls, require_parent: bool = True) -> Settings:
        load_dotenv()
        load_dotenv(Path("..") / ".env")
        e2b = os.environ.get("E2B_API_KEY")
        if not e2b:
            raise ConfigError("Set E2B_API_KEY (https://e2b.dev/dashboard), in the environment or in .env.")
        api_key = os.environ.get("ONECLAW_API_KEY") or None
        token = None if api_key else cli_session_token()
        if not (api_key or token):
            raise ConfigError("Set ONECLAW_API_KEY (a 1ck_ user key from the 1Claw dashboard), "
                              "or log in with `npx -y @1claw/cli@latest login`.")
        s = cls(e2b, api_key, token, os.environ.get("ONECLAW_PARENT_AGENT_ID"), os.environ.get("ONECLAW_VAULT_ID"),
                os.environ.get("ONECLAW_BILLING") == "token")
        if require_parent and not (s.parent_agent_id and s.vault_id):
            raise ConfigError("Run `e2b-oneclaw-setup` once: it creates the parent agent and vault and writes "
                              "ONECLAW_PARENT_AGENT_ID and ONECLAW_VAULT_ID to .env.")
        return s

    def oneclaw_client(self):
        from oneclaw import create_client

        return create_client(api_key=self.oneclaw_api_key) if self.oneclaw_api_key else create_client(token=self.oneclaw_token)
