import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor as m


def make(tmp):
    m.DATA = tmp
    m.QUEUE = tmp / "queue.json"
    m.OUTBOX = tmp / "outbox.json"
    m.WAKE_WORDS = ["hey"]
    mon = m.Monitor("test-token")
    mon.self_id = "999"
    return mon


def msg(mid, content, bot=False, mentions=()):
    return {"id": mid, "channel_id": "111", "content": content,
            "author": {"id": "1" if not bot else "2", "username": "a", "bot": bot},
            "mentions": [{"id": x} for x in mentions], "timestamp": "t"}


def test_mention_flushes_immediately(tmp_path):
    mon = make(tmp_path)
    mon.on_message(msg("10", "hey、いる？"))
    queue = json.loads(m.QUEUE.read_text())
    assert len(queue) == 1 and queue[0]["messages"][0]["id"] == "10"


def test_plain_message_waits_for_batch(tmp_path):
    mon = make(tmp_path)
    mon.on_message(msg("10", "今日のごはん何にしよう"))
    assert not m.QUEUE.exists()
    mon.flush("111")
    assert len(json.loads(m.QUEUE.read_text())) == 1


def test_bot_only_loop_guard(tmp_path):
    mon = make(tmp_path)
    for i in range(5):
        mon.on_message(msg(str(i), "hey", bot=True))
    queue = json.loads(m.QUEUE.read_text())
    assert len(queue) == 2  # third bot message onwards is not queued


def test_outbox_validation(tmp_path):
    mon = make(tmp_path)
    mon.on_message(msg("10", "hey"))
    sent = []
    mon.rest = lambda method, path, body=None: sent.append((method, path, body))
    # reply to a message outside the item must not thread; unknown item dropped
    m.atomic_write(m.OUTBOX, [
        {"item": "10", "action": "reply", "text": "いるよ", "reply_to": "zzz"},
        {"item": "nope", "action": "reply", "text": "x"},
    ])
    mon.execute_outbox()
    assert len(sent) == 1
    assert "message_reference" not in sent[0][2]
    assert sent[0][2]["allowed_mentions"] == {"parse": []}
    assert json.loads(m.QUEUE.read_text()) == []
