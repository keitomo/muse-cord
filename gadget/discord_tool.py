#!/usr/bin/env python3
"""Discord tools for Muse, exposed as musegadget custom commands.

One script, dispatched by argv[1]: search / recent / channels / members /
post / react / thread / status. Parameters arrive as JSON on stdin;
results go out as JSON on stdout. The bot token comes from the
environment and never leaves this container.

Write commands validate here, in the tool, so a stray instruction in a
Discord log cannot post anywhere the bot cannot already see, ping
anyone outside the allowlist, or exceed the reply length limit.
There is deliberately no edit or delete.
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request

TOKEN = os.environ.get("MUSE_CORD_BOT_TOKEN", "")
if not TOKEN:
    try:
        TOKEN = open("/app/data/bot_token").read().strip()
    except OSError:
        pass
MAX_CHARS = int(os.environ.get("MUSE_CORD_MAX_REPLY_CHARS", "500"))
MENTION_ALLOW = {x.strip() for x in
                 os.environ.get("MUSE_CORD_MENTION_ALLOW_IDS", "").split(",")
                 if x.strip()}
try:
    with open("/app/data/users.json") as _f:
        MENTION_ALLOW |= {uid for uid, u in json.load(_f).items()
                          if u.get("mention")}
except (OSError, ValueError):
    pass
API = "https://discord.com/api/v10"


def rest(method, path, body=None):
    req = urllib.request.Request(
        API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bot {TOKEN}",
                 "Content-Type": "application/json",
                 "User-Agent": "muse-cord (https://github.com/keitomo/muse-cord)"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else None


def slim(m):
    return {"id": m["id"], "channel_id": m.get("channel_id"),
            "author": m["author"]["username"],
            "bot": bool(m["author"].get("bot")),
            "content": m.get("content", "")}


def visible_channels():
    guilds = rest("GET", "/users/@me/guilds")
    out = []
    for g in guilds:
        for c in rest("GET", f"/guilds/{g['id']}/channels"):
            if c["type"] in (0, 5, 15):  # text, announcement, forum
                out.append({"guild": g["name"], "guild_id": g["id"],
                            "channel": c["name"], "channel_id": c["id"]})
    return out


def check_channel(channel_id):
    if channel_id not in {c["channel_id"] for c in visible_channels()}:
        # Threads are not in the channel list; accept a thread whose
        # parent is visible.
        ch = rest("GET", f"/channels/{channel_id}")
        if str(ch.get("parent_id")) not in {
                c["channel_id"] for c in visible_channels()}:
            raise ValueError("channel not visible to the bot")


def log_action(cmd, detail):
    import datetime
    os.makedirs("/app/data", exist_ok=True)
    line = json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                       "cmd": cmd, **detail}, ensure_ascii=False)
    with open("/app/data/actions.log", "a") as f:
        f.write(line + "\n")


def main():
    cmd = sys.argv[1]
    p = json.load(sys.stdin) if not sys.stdin.isatty() else {}

    if cmd == "channels":
        print(json.dumps(visible_channels(), ensure_ascii=False))

    elif cmd == "recent":
        check_channel(str(p["channel_id"]))
        limit = min(int(p.get("limit", 20)), 50)
        msgs = rest("GET", f"/channels/{p['channel_id']}/messages?limit={limit}")
        print(json.dumps([slim(m) for m in reversed(msgs)], ensure_ascii=False))

    elif cmd == "search":
        guild_id = str(p["guild_id"])
        q = urllib.parse.urlencode({"content": p["query"], "limit": 25})
        res = rest("GET", f"/guilds/{guild_id}/messages/search?{q}")
        hits = [slim(m) for group in res.get("messages", []) for m in group
                if m.get("hit")]
        print(json.dumps(hits, ensure_ascii=False))

    elif cmd == "members":
        members = rest("GET", f"/guilds/{p['guild_id']}/members?limit=100")
        print(json.dumps(
            [{"id": m["user"]["id"], "username": m["user"]["username"],
              "bot": bool(m["user"].get("bot"))} for m in members],
            ensure_ascii=False))

    elif cmd == "post":
        text = str(p["text"]).strip()
        if not text or len(text) > MAX_CHARS or TOKEN in text:
            raise ValueError("empty, too long, or secret-bearing text")
        check_channel(str(p["channel_id"]))
        pinged = [u for u in re.findall(r"<@!?(\d+)>", text)
                  if u in MENTION_ALLOW]
        body = {"content": text,
                "allowed_mentions": {"parse": [], "users": pinged}}
        if p.get("reply_to"):
            body["message_reference"] = {"message_id": str(p["reply_to"])}
        msg = rest("POST", f"/channels/{p['channel_id']}/messages", body)
        log_action("post", {"channel_id": str(p["channel_id"]), "text": text})
        print(json.dumps({"posted": msg["id"] if msg else None}))

    elif cmd == "react":
        check_channel(str(p["channel_id"]))
        emoji = urllib.parse.quote(str(p["emoji"])[:32])
        rest("PUT", f"/channels/{p['channel_id']}/messages/"
                    f"{p['message_id']}/reactions/{emoji}/@me")
        log_action("react", {"channel_id": str(p["channel_id"]), "message_id": str(p["message_id"]), "emoji": str(p["emoji"])})
        print(json.dumps({"reacted": True}))

    elif cmd == "thread":
        check_channel(str(p["channel_id"]))
        body = {"name": str(p["name"])[:100], "auto_archive_duration": 1440}
        th = rest("POST", f"/channels/{p['channel_id']}/messages/"
                          f"{p['message_id']}/threads", body)
        log_action("thread", {"channel_id": str(p["channel_id"]), "name": str(p["name"])})
        print(json.dumps({"thread_id": th["id"]}))

    elif cmd == "status":
        # Presence needs the gateway; the monitor owns it, so leave a
        # request file it picks up. Text only, length-capped.
        text = str(p.get("text", ""))[:64]
        os.makedirs("/app/data", exist_ok=True)
        with open("/app/data/status.txt", "w") as f:
            f.write(text)
        print(json.dumps({"status": text}))

    elif cmd == "user_set":
        # Register how to call someone, and whether they may be pinged.
        # Only label/mention, only for a numeric user id, always logged.
        uid = str(p["user_id"])
        if not uid.isdigit():
            raise ValueError("user_id must be numeric")
        path = "/app/data/users.json"
        try:
            users = json.load(open(path))
        except (OSError, ValueError):
            users = {}
        entry = users.get(uid, {})
        if "label" in p:
            entry["label"] = str(p["label"])[:64]
        if "mention" in p:
            entry["mention"] = bool(p["mention"])
        users[uid] = entry
        os.makedirs("/app/data", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(users, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        with open("/app/data/users.log", "a") as f:
            f.write(json.dumps({"user_id": uid, **entry},
                               ensure_ascii=False) + "\n")
        print(json.dumps({"saved": uid, **entry}, ensure_ascii=False))

    else:
        raise ValueError(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
