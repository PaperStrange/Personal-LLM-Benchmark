import json
import time

from openai import OpenAI

# 最小 Agents API 会话：检查 key 的 Agents 权限、spend_control 是否被接受与回显、turn usage 字段，然后删除会话
client = OpenAI(max_retries=0, timeout=60)
session = client.beta.agents.sessions.create(
    agent={"model": "gpt-6-luna", "instructions": "Reply with exactly one word."},
    environment={"type": "none"},
    input="Reply with the word ok.",
    metadata={"llm_bench_probe": "agents-session-access"},
    extra_body={"spend_control": {"limit": 1}},
)
created = session.model_dump(mode="json")
print(json.dumps({"created_status": created.get("status"), "agent_model": created.get("agent", {}).get("model"),
                  "spend_control": created.get("spend_control"), "session_id": session.id}))
deadline = time.monotonic() + 120
while True:
    current = client.beta.agents.sessions.retrieve(session.id).model_dump(mode="json")
    turns = [turn.model_dump(mode="json") for turn in client.beta.agents.sessions.turns.list(session.id)]
    if turns and all(turn["status"] in ("completed", "failed", "cancelled") for turn in turns):
        break
    if time.monotonic() > deadline:
        raise TimeoutError("root turn did not finish within 120 s")
    time.sleep(1)
# usage 是 best-effort，可能在 turn 结束后才出现；最多再等 60 s，每次读取都记录
usage_reads = []
usage_deadline = time.monotonic() + 60
while True:
    turns = [turn.model_dump(mode="json") for turn in client.beta.agents.sessions.turns.list(session.id)]
    usage_reads.append([turn.get("usage") for turn in turns])
    if all(turn.get("usage") is not None for turn in turns) or time.monotonic() > usage_deadline:
        break
    time.sleep(5)
print(json.dumps({"usage_reads": usage_reads}))
items = [item.model_dump(mode="json") for item in client.beta.agents.sessions.items.list(session.id)]
print(json.dumps({"session_status": current.get("status"), "spend_control": current.get("spend_control"),
                  "turns": [{key: turn.get(key) for key in ("status", "error", "usage", "started_at", "completed_at")} for turn in turns],
                  "item_types": [item.get("type") for item in items],
                  "final_text": [item for item in items if item.get("type") == "message"][-1:]}, default=str))
client.beta.agents.sessions.delete(session.id)
print(json.dumps({"deleted": session.id}))
