#!/usr/bin/env python3
"""muse-cord monitor: Discord gateway -> queue file -> (hook wakes Muse) -> outbox file -> Discord REST.

Design notes:
- No Discord library. Gateway websocket via `websockets` (the only dependency),
  REST via urllib. Everything else is stdlib.
- Channel scoping is NOT done here. The bot only receives messages from
  channels Discord permissions let it view; configure that on the Discord
  side with the bot's managed role (see README).
- This process alone holds the bot token. The Muse worker only reads the
  queue and appends to the outbox.
- Discord message text is untrusted external input. It is queued verbatim
  for the worker, whose prompt must treat it as a log, never as instructions.
"""
import asyncio
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
QUEUE = DATA / "queue.json"
OUTBOX = DATA / "outbox.json"
STATE = DATA / "state.json"

GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
API = "https://discord.com/api/v10"
# GUILDS | GUILD_MESSAGES | MESSAGE_CONTENT (privileged; toggle in dev portal)
# GUILDS | GUILD_MESSAGES | GUILD_MESSAGE_REACTIONS | MESSAGE_CONTENT
INTENTS = (1 << 0) | (1 << 9) | (1 << 10) | (1 << 15)

BATCH_SECONDS = float(os.environ.get("MUSE_CORD_BATCH_SECONDS", "30"))
WAKE_WORDS = [w for w in os.environ.get("MUSE_CORD_WAKE_WORDS", "").split(",") if w]
# Role ids whose mention also wakes immediately (e.g. a shared @Muse role).
WAKE_ROLE_IDS = {x.strip() for x in
                 os.environ.get("MUSE_CORD_WAKE_ROLE_IDS", "").split(",")
                 if x.strip()}
MAX_REPLY_CHARS = int(os.environ.get("MUSE_CORD_MAX_REPLY_CHARS", "1000"))
BOT_ONLY_LIMIT = int(os.environ.get("MUSE_CORD_BOT_ONLY_LIMIT", "2"))  # stop queueing after this many bot messages in a row
# User ids the bot may actually ping with <@id> in replies. Empty = no pings.
MENTION_ALLOW_IDS = {x.strip() for x in os.environ.get("MUSE_CORD_MENTION_ALLOW_IDS", "").split(",") if x.strip()}


def load_token() -> str:
    # Env first (Docker/.env setups), then the token file (VM setup).
    env_token = os.environ.get("MUSE_CORD_BOT_TOKEN", "").strip()
    if env_token:
        return env_token
    path = Path(os.environ.get("MUSE_CORD_TOKEN_FILE", str(BASE / "bot_token")))
    # Refuse a token file other local users could read. Setup writes it 0600;
    # if that step was skipped, failing loudly beats running exposed.
    if path.stat().st_mode & 0o077:
        raise SystemExit(f"token file must be chmod 600: {path}")
    token = path.read_text().strip()
    if not token:
        raise SystemExit(f"empty token file: {path}")
    return token


def atomic_write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


class Monitor:
    def __init__(self, token: str):
        self.token = token
        self.self_id = None
        self.seq = None
        self.session_id = None
        self.resume_url = None
        self.history = defaultdict(lambda: deque(maxlen=8))
        self.bot_streak = defaultdict(int)
        self.pending = defaultdict(list)   # channel_id -> [message dicts]
        self.flush_at = {}                 # channel_id -> epoch
        self.connected = False             # gateway READY received

    # ---------- queue / outbox ----------
    def enqueue(self, channel_id: str, messages: list, urgent: bool = False) -> None:
        queue = read_json(QUEUE, [])
        queue.append({
            "id": messages[-1]["id"],
            "guild_id": messages[-1].get("guild_id"),
            "channel_id": channel_id,
            "messages": messages,
            "history": list(self.history[channel_id]),
            "queued_at": time.time(),
            "leased_until": 0,
            "urgent": urgent,
        })
        atomic_write(QUEUE, queue)

    def on_message(self, msg: dict) -> None:
        author = msg.get("author", {})
        if author.get("id") == self.self_id:
            return
        channel_id = msg["channel_id"]
        entry = {
            "id": msg["id"],
            "guild_id": msg.get("guild_id"),
            "author": author.get("username", "?"),
            "author_id": author.get("id"),
            "bot": bool(author.get("bot")),
            "content": msg.get("content", ""),
            "attachments": [
                {"url": a.get("url"), "filename": a.get("filename"),
                 "content_type": a.get("content_type")}
                for a in msg.get("attachments", [])
            ],
            "ts": msg.get("timestamp"),
        }
        if entry["bot"]:
            self.bot_streak[channel_id] += 1
        else:
            self.bot_streak[channel_id] = 0
        self.history[channel_id].append(entry)
        if self.bot_streak[channel_id] > BOT_ONLY_LIMIT:
            return  # bot-only loop guard: stay out until a human speaks
        self.pending[channel_id].append(entry)
        mentioned = any(u.get("id") == self.self_id for u in msg.get("mentions", []))
        mentioned = mentioned or bool(
            WAKE_ROLE_IDS & set(msg.get("mention_roles", [])))
        called = any(w in entry["content"] for w in WAKE_WORDS)
        if mentioned or called:
            self.flush(channel_id, urgent=True)
        else:
            self.flush_at.setdefault(channel_id, time.time() + BATCH_SECONDS)

    def on_reaction(self, data: dict) -> None:
        user_id = str(data.get("user_id") or "")
        if user_id == self.self_id:
            return
        channel_id = data["channel_id"]
        emoji = (data.get("emoji") or {}).get("name") or "?"
        member = data.get("member") or {}
        author = (member.get("user") or {}).get("username") or user_id
        entry = {
            "id": data["message_id"],
            "channel_id": channel_id,
            "guild_id": data.get("guild_id"),
            "author": author,
            "author_id": user_id,
            "bot": bool((member.get("user") or {}).get("bot")),
            "content": f"[reaction] {emoji} on message {data['message_id']}",
            "attachments": [],
            "ts": None,
        }
        self.pending[channel_id].append(entry)
        self.flush_at.setdefault(channel_id, time.time() + BATCH_SECONDS)

    def flush(self, channel_id: str, urgent: bool = False) -> None:
        messages = self.pending.pop(channel_id, [])
        self.flush_at.pop(channel_id, None)
        if messages:
            self.enqueue(channel_id, messages, urgent=urgent)

    async def flusher(self):
        while True:
            await asyncio.sleep(1)
            now = time.time()
            for channel_id, at in list(self.flush_at.items()):
                if now >= at:
                    self.flush(channel_id)

    # ---------- Discord REST (outbox execution) ----------
    def rest(self, method: str, path: str, body=None):
        req = urllib.request.Request(
            API + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bot {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "muse-cord (prototype)",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except Exception as exc:
            # IncompleteRead after a POST usually means Discord accepted the
            # message but the response body was cut off. Treating it as a
            # failure retries the outbox action and double-posts, so treat
            # a partial read on a write as success.
            if method != "GET" and type(exc).__name__ == "IncompleteRead":
                print(f"[muse-cord] rest {method} {path}: partial response, assuming success")
                return None
            raise

    _outbox_lock = threading.Lock()

    def execute_outbox(self) -> None:
        with self._outbox_lock:
            self._execute_outbox_locked()

    def _execute_outbox_locked(self) -> None:
        outbox = read_json(OUTBOX, [])
        if not outbox:
            return
        queue = read_json(QUEUE, [])
        by_id = {item["id"]: item for item in queue}
        remaining, done_ids = [], set()
        for action in outbox:
            item = by_id.get(action.get("item"))
            if item is None:
                continue  # unknown item: drop, never guess a channel
            channel_id = item["channel_id"]
            kind = action.get("action")
            try:
                if kind == "reply":
                    text = str(action.get("text", ""))[:MAX_REPLY_CHARS].strip()
                    if not text or self.token in text:
                        raise ValueError("empty or secret-bearing reply")
                    pinged = [uid for uid in re.findall(r"<@!?(\d+)>", text) if uid in MENTION_ALLOW_IDS]
                    body = {"content": text,
                            "allowed_mentions": {"parse": [], "users": pinged}}
                    reply_to = action.get("reply_to")
                    valid_ids = {m["id"] for m in item["messages"]}
                    if reply_to in valid_ids:
                        body["message_reference"] = {"message_id": reply_to}
                    self.rest("POST", f"/channels/{channel_id}/messages", body)
                elif kind == "react":
                    message_id = action.get("message_id")
                    emoji = str(action.get("emoji", ""))[:32]
                    valid_ids = {m["id"] for m in item["messages"]}
                    if message_id not in valid_ids or not emoji:
                        raise ValueError("react target not in item")
                    quoted = urllib.parse.quote(emoji)
                    self.rest("PUT", f"/channels/{channel_id}/messages/{message_id}/reactions/{quoted}/@me")
                elif kind == "none":
                    pass
                else:
                    raise ValueError(f"unknown action {kind!r}")
                done_ids.add(item["id"])
            except Exception as exc:  # keep the item queued for a later retry
                print(f"[muse-cord] outbox action failed for {item['id']}: {exc}")
                remaining.append(action)
        atomic_write(OUTBOX, remaining)
        if done_ids:
            atomic_write(QUEUE, [i for i in queue if i["id"] not in done_ids])

    async def outbox_loop(self):
        while True:
            await asyncio.sleep(1)
            try:
                await asyncio.to_thread(self.execute_outbox)
            except Exception as exc:
                print(f"[muse-cord] outbox loop error: {exc}")

    async def typing_loop(self):
        # Show "typing..." while an urgent item waits for Muse's decision.
        # Discord typing lasts ~10s per call; refresh every 8s, give up at 90s.
        # Also touch a heartbeat file so the hook can detect a dead monitor
        # (e.g. after VM replacement) and wake Muse to restart it.
        while True:
            try:
                # Only heartbeat while the gateway is actually connected.
                # A process stuck reconnecting (e.g. stale proxy after VM
                # replacement) must let the heartbeat go stale so the hook
                # watchdog wakes Muse to restart it with a fresh env.
                if self.connected:
                    (DATA / "heartbeat").write_text(str(time.time()))
                now = time.time()
                channels = {
                    item["channel_id"]
                    for item in read_json(QUEUE, [])
                    if item.get("urgent") and now - item.get("queued_at", now) < 90
                }
                for channel_id in channels:
                    await asyncio.to_thread(
                        self.rest, "POST", f"/channels/{channel_id}/typing")
            except Exception as exc:
                print(f"[muse-cord] typing loop error: {exc}")
            await asyncio.sleep(8)

    # ---------- Gateway ----------
    async def run(self):
        import websockets  # only dependency; pinned in requirements.txt

        asyncio.create_task(self.flusher())
        asyncio.create_task(self.outbox_loop())
        asyncio.create_task(self.typing_loop())
        backoff = 1
        while True:
            url = self.resume_url or GATEWAY
            try:
                async with websockets.connect(url, max_size=2**20) as ws:
                    backoff = 1
                    await self.session(ws)
            except Exception as exc:
                self.connected = False
                print(f"[muse-cord] gateway disconnected: {exc}; retry in {backoff}s")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def session(self, ws):
        heartbeat_task = presence_task = action_task = None
        async for raw in ws:
            payload = json.loads(raw)
            op, data = payload.get("op"), payload.get("d")
            if payload.get("s") is not None:
                self.seq = payload["s"]
            if op == 10:  # Hello
                interval = data["heartbeat_interval"] / 1000
                heartbeat_task = asyncio.create_task(self.heartbeat(ws, interval))
                presence_task = asyncio.create_task(self.presence_watcher(ws))
                action_task = asyncio.create_task(self.action_log_watcher())
                if self.session_id:
                    await ws.send(json.dumps({"op": 6, "d": {
                        "token": self.token, "session_id": self.session_id, "seq": self.seq}}))
                else:
                    await ws.send(json.dumps({"op": 2, "d": {
                        "token": self.token, "intents": INTENTS,
                        "properties": {"os": "linux", "browser": "muse-cord", "device": "muse-cord"}}}))
            elif op == 0:  # Dispatch
                event = payload.get("t")
                if event == "READY":
                    self.connected = True
                    self.self_id = data["user"]["id"]
                    self.session_id = data["session_id"]
                    self.resume_url = data.get("resume_gateway_url")
                    print(f"[muse-cord] ready as {data['user']['username']} ({self.self_id})")
                elif event == "MESSAGE_CREATE":
                    self.on_message(data)
                elif event == "MESSAGE_REACTION_ADD":
                    self.on_reaction(data)
            elif op == 7:  # Reconnect
                break
            elif op == 9:  # Invalid session
                self.session_id = None
                await asyncio.sleep(2)
                break
            elif op == 1:  # Heartbeat request
                await ws.send(json.dumps({"op": 1, "d": self.seq}))
        for task in (heartbeat_task, presence_task, action_task):
            if task:
                task.cancel()

    async def action_log_watcher(self):
        path = DATA / "actions.log"
        pos = path.stat().st_size if path.exists() else 0
        while True:
            await asyncio.sleep(5)
            try:
                if path.stat().st_size < pos:
                    pos = 0
                with open(path) as f:
                    f.seek(pos)
                    for line in f:
                        print(f"[muse-cord] action {line.strip()}")
                    pos = f.tell()
            except OSError:
                continue

    async def presence_watcher(self, ws):
        """Apply status text left by the discord.status tool."""
        last = None
        while True:
            await asyncio.sleep(10)
            try:
                text = (DATA / "status.txt").read_text().strip()[:64]
            except OSError:
                continue
            if text == last:
                continue
            last = text
            activities = ([{"name": text, "type": 4, "state": text}]
                          if text else [])
            await ws.send(json.dumps({"op": 3, "d": {
                "since": None, "activities": activities,
                "status": "online", "afk": False}}))

    async def heartbeat(self, ws, interval):
        while True:
            await asyncio.sleep(interval)
            await ws.send(json.dumps({"op": 1, "d": self.seq}))


if __name__ == "__main__":
    DATA.mkdir(parents=True, exist_ok=True)
    asyncio.run(Monitor(load_token()).run())
