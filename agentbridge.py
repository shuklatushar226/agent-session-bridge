#!/usr/bin/env python3
"""agentbridge - move a coding-agent session from one AI agent to another.

    agentbridge.py <session> --to {claude,codex,markdown} [--from AGENT] [--cwd DIR] [--title T] [--out FILE]

<session> is a session id or a path to a session file. Every reader turns a
session into the same neutral shape, every writer consumes it, so supporting a
new agent means adding one function to READERS and/or WRITERS.

Carried over: your prompts and the agent's replies, in order. Tool calls are
flattened to one line of text; tool outputs and hidden reasoning are dropped
(the files they produced are still on disk).
"""
import argparse, datetime, glob, json, os, pathlib, re, sqlite3, sys, uuid

HOME = pathlib.Path.home()
OPENCODE_DB = HOME / ".local/share/opencode/opencode.db"
# Blocks the harness injects into "user" messages; not something the user typed.
INJECTED = re.compile(
    r"<(in-app-browser-context|environment_context|user_instructions|skills_instructions|permissions instructions"
    r"|system-reminder|local-command-stdout|local-command-stderr|local-command-caveat|command-name|command-message"
    r"|command-args)[^>]*>.*?</\1>", re.S)


def new_session(agent):
    return {"agent": agent, "cwd": None, "title": None, "turns": []}  # turns: [role, text, iso_timestamp]


def add(s, role, text, ts):
    """Append a turn, merging consecutive same-role turns so roles strictly alternate."""
    text = (text or "").strip()
    if not text:
        return
    if s["turns"] and s["turns"][-1][0] == role:
        s["turns"][-1][1] += "\n\n" + text
    else:
        s["turns"].append([role, text, ts])


def tool_line(name, args):
    if not isinstance(args, str):
        args = json.dumps(args, ensure_ascii=False)
    return f"[tool call: {name} {args}]".replace("\n", " ")[:320]


def jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                continue  # a half-written last line while the agent is still running


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


# ---------------------------------------------------------------- readers

def read_codex(path):
    s = new_session("codex")
    for d in jsonl(path):
        p, ts = d.get("payload") or {}, d.get("timestamp") or now()
        if d.get("type") == "session_meta":
            s["cwd"] = p.get("cwd")
        if d.get("type") != "response_item":
            continue
        if p.get("type") == "message" and p.get("role") in ("user", "assistant"):
            text = "".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict))
            if p["role"] == "user":
                text = INJECTED.sub("", text)
                if text.lstrip().startswith("<") or "AGENTS.md" in text[:300]:
                    continue  # harness-injected context, not a typed prompt
            add(s, p["role"], text, ts)
        elif p.get("type") in ("custom_tool_call", "function_call"):
            add(s, "assistant", tool_line(p.get("name", ""), p.get("input") or p.get("arguments") or ""), ts)
    return s


def read_claude(path):
    s = new_session("claude")
    for d in jsonl(path):
        if d.get("type") == "ai-title":
            s["title"] = d.get("aiTitle")
        if d.get("type") not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
            continue
        s["cwd"] = s["cwd"] or d.get("cwd")
        content = (d.get("message") or {}).get("content")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        for b in content or []:
            if b.get("type") == "text":
                text = b.get("text", "")
                add(s, d["type"], INJECTED.sub("", text) if d["type"] == "user" else text, d.get("timestamp"))
            elif b.get("type") == "tool_use":
                add(s, "assistant", tool_line(b.get("name", ""), b.get("input")), d.get("timestamp"))
    return s


def read_opencode(session_id):
    s = new_session("opencode")
    db = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True)
    row = db.execute("select directory, title from session where id = ?", (session_id,)).fetchone()
    if not row:
        sys.exit(f"opencode session not found: {session_id}")
    s["cwd"], s["title"] = row
    rows = db.execute(
        "select json_extract(m.data, '$.role'), p.data, p.time_created from part p join message m on m.id = p.message_id"
        " where p.session_id = ? order by m.time_created, m.id, p.id", (session_id,))
    for role, data, ms in rows:
        p = json.loads(data)
        ts = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        if p.get("type") == "text" and not p.get("synthetic"):
            add(s, role, p.get("text"), ts)
        elif p.get("type") == "tool":
            add(s, "assistant", tool_line(p.get("tool", ""), (p.get("state") or {}).get("input")), ts)
    return s


# ---------------------------------------------------------------- writers

def write_claude(s, out=None):
    sid, cwd = str(uuid.uuid4()), s["cwd"]
    out = pathlib.Path(out) if out else HOME / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / f"{sid}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    parent = None
    with open(out, "w", encoding="utf-8") as f:
        for role, text, ts in s["turns"]:
            u = str(uuid.uuid4())
            base = {"parentUuid": parent, "isSidechain": False, "uuid": u, "timestamp": ts, "userType": "external",
                    "entrypoint": "cli", "cwd": cwd, "sessionId": sid, "version": "2.1.311", "gitBranch": "HEAD"}
            if role == "user":
                base.update(type="user", message={"role": "user", "content": text})
            else:
                base.update(type="assistant", message={
                    "model": "<synthetic>", "id": "msg_" + uuid.uuid4().hex[:24], "type": "message",
                    "role": "assistant", "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                    "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0,
                                                     "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}})
            f.write(json.dumps(base) + "\n")
            parent = u
        f.write(json.dumps({"type": "ai-title", "aiTitle": s["title"], "sessionId": sid}) + "\n")
    return out, f"cd {cwd} && claude --resume {sid}"


def write_codex(s, out=None):
    sid, t = str(uuid.uuid4()), datetime.datetime.now()
    out = pathlib.Path(out) if out else (
        HOME / ".codex/sessions" / t.strftime("%Y/%m/%d") / f"rollout-{t.strftime('%Y-%m-%dT%H-%M-%S')}-{sid}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"id": sid, "session_id": sid, "timestamp": now(), "cwd": s["cwd"], "originator": "agentbridge",
            "cli_version": "0.169.0", "source": "cli", "thread_source": "user", "model_provider": "openai"}
    with open(out, "w", encoding="utf-8") as f:
        f.write(json.dumps({"timestamp": now(), "type": "session_meta", "payload": meta}) + "\n")
        for role, text, ts in s["turns"]:
            kind = "input_text" if role == "user" else "output_text"
            f.write(json.dumps({"timestamp": ts, "type": "response_item", "payload": {
                "type": "message", "role": role, "content": [{"type": kind, "text": text}]}}) + "\n")
    return out, f"cd {s['cwd']} && codex resume {sid}"


def write_markdown(s, out=None):
    """Works with every agent: hand it the file (@-mention, attach or paste)."""
    out = pathlib.Path(out or f"session-{s['agent']}-{datetime.datetime.now():%Y%m%d-%H%M%S}.md")
    body = [f"# {s['title']}", f"Working directory: `{s['cwd']}`. Continue this session from where it stopped."]
    body += [f"## {'User' if role == 'user' else 'Assistant'}\n\n{text}" for role, text, _ in s["turns"]]
    out.write_text("\n\n".join(body) + "\n", encoding="utf-8")
    return out, f"give {out} to any agent, e.g.  gemini -p 'read {out} and continue'"


READERS = {"codex": read_codex, "claude": read_claude, "opencode": read_opencode}
WRITERS = {"claude": write_claude, "codex": write_codex, "markdown": write_markdown}
# Where each file-based agent keeps sessions; {id} is the session id.
STORES = {"codex": [".codex/sessions/**/*{id}*.jsonl", ".codex/archived_sessions/**/*{id}*.jsonl"],
          "claude": [".claude/projects/*/{id}.jsonl"]}


def locate(session, agent=None):
    """Resolve a session id or path to (agent, reader argument)."""
    if os.path.exists(session):
        if not agent:
            first = next(jsonl(session), {})
            agent = "codex" if first.get("type") == "session_meta" or "payload" in first else "claude"
        return agent, session
    if agent == "opencode" or (not agent and session.startswith("ses_")):
        return "opencode", session
    for name in [agent] if agent else STORES:
        for pattern in STORES.get(name, []):
            hits = glob.glob(str(HOME / pattern.format(id=glob.escape(session))), recursive=True)
            if hits:
                return name, hits[0]
    sys.exit(f"session not found: {session}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("session", help="session id or path to a session file")
    ap.add_argument("--to", required=True, choices=WRITERS)
    ap.add_argument("--from", dest="src", choices=READERS, help="source agent (auto-detected if omitted)")
    ap.add_argument("--cwd", help="project directory (default: the one recorded in the session)")
    ap.add_argument("--title", help="title shown in the target agent's session list")
    ap.add_argument("--out", help="write here instead of the target agent's session store")
    a = ap.parse_args(argv)

    agent, src = locate(a.session, a.src)
    s = READERS[agent](src)
    if not s["turns"]:
        sys.exit("no user/assistant messages found in that session")
    if s["turns"][0][0] != "user":  # targets expect the conversation to open with a user turn
        s["turns"].insert(0, ["user", "(session imported by agentbridge)", s["turns"][0][2]])
    s["cwd"] = os.path.abspath(a.cwd or s["cwd"] or os.getcwd())
    s["title"] = a.title or f"{s['title'] or pathlib.Path(s['cwd']).name} (imported from {agent})"
    out, hint = WRITERS[a.to](s, a.out)
    print(f"{agent} -> {a.to}: {len(s['turns'])} turns, {sum(len(t[1]) for t in s['turns'])} chars -> {out}",
          file=sys.stderr)
    print(hint)


if __name__ == "__main__":
    main()
