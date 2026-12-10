"""Write Priya's Vapi tool definitions and instructions to vapi/ for reading and review.

The code in backend/app/vapi/ is the source of truth; the sync sends that to Vapi. Re-run this
after changing a tool or the prompt:  python scripts/export_vapi.py
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("SESSION_SECRET", "export-only-not-a-real-secret-0123456789")

from app.vapi.prompt import PROMPT_VERSION, first_message, system_prompt  # noqa: E402
from app.vapi.tools import DEFINITIONS, tool_messages  # noqa: E402

out = ROOT / "vapi"
out.mkdir(exist_ok=True)
tools = [
    {
        "type": "function",
        "function": d,
        "server": {"url": "<PUBLIC_BASE_URL>/api/vapi/tools", "timeoutSeconds": 20,
                   "credentialId": "<VAPI_CREDENTIAL_ID>"},
        "messages": tool_messages(d["name"]),
    }
    for d in DEFINITIONS
]
(out / "tools.json").write_text(json.dumps(tools, indent=2, ensure_ascii=False) + "\n", "utf-8")
(out / "assistant_prompt.md").write_text(
    f"# Priya: assistant instructions ({PROMPT_VERSION})\n\n"
    "Generated from backend/app/vapi/prompt.py. The sync writes these into the Vapi assistant.\n\n"
    f"## First message\n\n{first_message()}\n\n## System prompt\n\n```text\n{system_prompt()}\n```\n",
    "utf-8",
)
print(f"Wrote {len(tools)} tools and the prompt to {out}")
