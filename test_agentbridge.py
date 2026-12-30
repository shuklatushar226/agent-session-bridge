"""Round-trip check, no agents needed: python3 test_agentbridge.py"""
import json, pathlib, tempfile

import agentbridge as ab

tmp = pathlib.Path(tempfile.mkdtemp())
codex = tmp / "rollout.jsonl"
rows = [
    {"type": "session_meta", "payload": {"cwd": "/tmp/proj"}},
    {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "<environment_context>\n<cwd>/x</cwd>\n</environment_context>"}]}},
    {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "build the app"}]}},
    {"type": "response_item", "payload": {"type": "reasoning", "encrypted_content": "secret"}},
    {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [
        {"type": "output_text", "text": "On it."}]}},
    {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "ls\n-la"}},
    {"type": "response_item", "payload": {"type": "custom_tool_call_output", "output": "big output"}},
    {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "thanks"}]}},
]
codex.write_text("".join(json.dumps({"timestamp": "2026-01-01T00:00:00.000Z", **r}) + "\n" for r in rows) + '{"trunc')

expected = [["user", "build the app"], ["assistant", "On it.\n\n[tool call: exec ls -la]"], ["user", "thanks"]]


def turns(s):
    return [t[:2] for t in s["turns"]]


s = ab.read_codex(codex)
assert s["cwd"] == "/tmp/proj" and turns(s) == expected, turns(s)
assert ab.locate(str(codex))[0] == "codex"

# codex -> claude -> codex keeps the conversation intact
s["title"] = "t"
claude, _ = ab.write_claude(s, tmp / "claude.jsonl")
assert ab.locate(str(claude))[0] == "claude"
back = ab.read_claude(claude)
assert turns(back) == expected and back["title"] == "t" and back["cwd"] == "/tmp/proj"
again, _ = ab.write_codex(back, tmp / "codex2.jsonl")
assert turns(ab.read_codex(again)) == expected

md, _ = ab.write_markdown(s, tmp / "s.md")
assert "## User\n\nbuild the app" in md.read_text() and "secret" not in md.read_text()
print("ok")
