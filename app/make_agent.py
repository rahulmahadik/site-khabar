"""Creates the agent of Ask Site Khabar at Sarvam and makes it live. Run again, it brings the same agent up to date.

uv run python -m app.make_agent
"""

import re
import sys
from pathlib import Path

import httpx

from app.ask import functions
from app.config import ROOT, Settings
from app.sarvam import AGENTS_AT, MOST_ROUNDS

NAME = "site-khabar-helper"
INSTRUCTIONS = ROOT / "docs" / "cowork" / "instructions.md"
ENV, KEY = ROOT / ".env", "COWORK_AGENT_ID"
SETTINGS = {
    "version": 1, "model": "sarvam-105b", "reasoning": "none", "temperature": 0.1, "max_output_tokens": 1500,
    "limits": {"max_turns": MOST_ROUNDS, "max_tool_calls_per_turn": 6, "max_tokens_per_turn": 120_000},
    # It has no other tools than the functions of this app.
    "builtin_tools": dict.fromkeys(("web_search", "sandbox", "code_mode", "todo", "schedules", "clarify", "subagents"), False),
    "functions": functions(), "function_timeout_seconds": 30,
}


def make(client: httpx.Client, agent_id: str, instructions: str) -> str:
    def send(method: str, path: str, body: dict) -> dict:
        answer = client.request(method, AGENTS_AT + path, json=body)
        if answer.is_error:
            sys.exit(f"Sarvam said {answer.status_code}: {answer.text[:300]}")
        return answer.json() if answer.content else {}

    if agent_id:
        send("PUT", f"/v1/agents/{agent_id}/instructions", {"data": instructions})
        send("PATCH", f"/v1/agents/{agent_id}/settings", SETTINGS)
    else:
        agent_id = send("POST", "/v2/agents", {"name": NAME, "instructions": instructions, "settings": SETTINGS})["id"]
    send("POST", f"/v2/agents/{agent_id}/versions", {"note": "From the repository"})
    send("POST", f"/v2/agents/{agent_id}/deploy", {})
    return agent_id


def keep(agent_id: str, file: Path = ENV) -> None:
    """Fills in the empty line for it, or adds one at the end. No other line is touched."""
    text, line = file.read_text("utf-8") if file.exists() else "", f"{KEY}={agent_id}"
    if re.search(rf"^{KEY}=", text, re.MULTILINE):
        file.write_text(re.sub(rf"^{KEY}=.*$", line, text, flags=re.MULTILINE), "utf-8")
    else:
        with file.open("a", encoding="utf-8") as end:
            end.write(("\n" if text and not text.endswith("\n") else "") + line + "\n")


def main() -> None:
    settings = Settings()
    key = settings.sarvam_api_key.get_secret_value()
    if not key:
        sys.exit("Set SARVAM_API_KEY in .env first.")
    headers = {"Authorization": f"Bearer {key}", "X-Panja-Origin": "managed_agents"}
    with httpx.Client(headers=headers, timeout=30) as client:
        agent_id = make(client, settings.cowork_agent_id, INSTRUCTIONS.read_text("utf-8"))
    if agent_id != settings.cowork_agent_id:
        keep(agent_id)
    print(f"The agent is live. Its id stands in .env as {KEY}. Start the app again.")


if __name__ == "__main__":
    main()
