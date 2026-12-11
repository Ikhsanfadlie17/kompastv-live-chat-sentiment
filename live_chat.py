"""Collect the KompasTV live chat and classify messages on the local CPU."""

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sentiment import CANDIDATES, COUNTS, SCORED, classify

ROOT = Path(__file__).resolve().parent
VIDEO_ID = "ipuGdetYylg"
VIDEO_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
LIVE_DB = ROOT / "data" / "kompastv.sqlite3"
SNAPSHOT_DB = ROOT / "data" / "snapshot-naive-bayes.sqlite3"
DEMO_DB = ROOT / "data" / "demo.sqlite3"
BATCH_SIZE = 200


class ServiceError(RuntimeError):
    def __init__(self, message, *, reason="", retryable=False):
        super().__init__(message)
        self.reason = reason
        self.retryable = retryable


@contextmanager
def database(path):
    connection = sqlite3.connect(path, timeout=15)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with database(path) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, published_at TEXT NOT NULL, text TEXT NOT NULL,
                amran TEXT, sugiono TEXT
            );
            CREATE TABLE IF NOT EXISTS removed (id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)


def write_state(connection, **values):
    connection.executemany("INSERT OR REPLACE INTO state VALUES (?, ?)", values.items())


def set_state(path, **values):
    with database(path) as connection:
        write_state(connection, **values)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def store(path, rows, *, removed=(), **state):
    with database(path) as connection:
        connection.executemany("INSERT OR IGNORE INTO removed VALUES (?)", ((item,) for item in removed))
        connection.executemany("""
            INSERT OR IGNORE INTO messages (id, published_at, text)
            SELECT ?1, ?2, ?3 WHERE NOT EXISTS (SELECT 1 FROM removed WHERE id = ?1)
        """, rows)
        connection.executemany("DELETE FROM messages WHERE id = ?", ((item,) for item in removed))
        write_state(connection, **state)


def seed_snapshot():
    initialize(SNAPSHOT_DB)
    source = ROOT / "snapshot-kompastv.txt"
    if not source.is_file():
        return
    lines = source.read_text(encoding="utf-8").splitlines()
    store(SNAPSHOT_DB, [(hashlib.sha256(line.encode()).hexdigest(), "", line) for line in lines if line.strip()])


def seed_demo():
    initialize(DEMO_DB)
    start = datetime(2026, 12, 11, 7, tzinfo=timezone.utc)
    messages = (
        (0, "Saya dukung Amran"),
        (0, "Amran tegas dan disiplin"),
        (1, "Saya pilih Sugiono"),
        (1, "Kapan sidangnya mulai?"),
        (2, "Sugiono mantap maju terus"),
        (2, "Sugiono pantas memimpin"),
        (3, "Saya tetap dukung Amran"),
        (4, "Amran bagus kinerjanya"),
        (4, "Amran merakyat"),
        (5, "Saya pilih Sugiono"),
        (5, "Amran kurang meyakinkan"),
        (6, "Sugiono orang yang tepat"),
        (7, "Sugiono layak memimpin"),
        (7, "Sepertinya Sugiono yang terpilih"),
        (8, "Saya pilih Amran"),
    )
    store(DEMO_DB, [
        (f"demo-{index}", (start + timedelta(minutes=minute)).isoformat(), text)
        for index, (minute, text) in enumerate(messages)
    ])
    analyze_once(DEMO_DB)


def request_json(request):
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        reason = ""
        try:
            reason = json.load(error)["error"]["errors"][0]["reason"]
        except (ValueError, KeyError, IndexError, TypeError):
            pass
        raise ServiceError(f"YouTube mengembalikan HTTP {error.code}.", reason=reason,
                           retryable=error.code >= 500) from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise ServiceError("Tidak dapat membaca respons YouTube.", retryable=True) from None


def youtube(resource, key, **parameters):
    # Send the key as a header so it cannot appear in a logged request URL.
    request = Request(
        f"https://youtube.googleapis.com/youtube/v3/{resource}?{urlencode(parameters)}",
        headers={"X-Goog-Api-Key": key, "Accept": "application/json"},
    )
    return request_json(request)


def capture(path, key, stop):
    set_state(path, capture_status="Menyambung ke YouTube")
    try:
        videos = youtube("videos", key, id=VIDEO_ID, part="liveStreamingDetails")["items"]
        details = videos[0].get("liveStreamingDetails", {}) if videos else {}
        chat_id = details.get("activeLiveChatId")
        if not chat_id:
            result = "Siaran telah berakhir." if details.get("actualEndTime") else "Live chat tidak tersedia."
            set_state(path, capture_status=result)
            return

        with database(path) as connection:
            state = dict(connection.execute("SELECT key, value FROM state"))
        page_token = state.get("page_token") if state.get("chat_id") == chat_id else None
        while not stop.is_set():
            params = {"pageToken": page_token} if page_token else {}
            try:
                page = youtube("liveChat/messages", key, liveChatId=chat_id,
                               part="id,snippet", maxResults=500, **params)
            except ServiceError as error:
                if error.reason == "pageTokenInvalid" and page_token:
                    page_token = None
                    set_state(path, page_token="", capture_note="Token lama kedaluwarsa. Sebagian chat mungkin terlewat.")
                    continue
                if error.retryable or error.reason == "rateLimitExceeded":
                    set_state(path, capture_status="Koneksi tersendat, mencoba lagi")
                    stop.wait(15)
                    continue
                raise

            rows, removed = [], []
            for item in page.get("items", []):
                snippet = item["snippet"]
                kind = snippet["type"]
                if kind == "messageDeletedEvent":
                    removed.append(snippet["messageDeletedDetails"]["deletedMessageId"])
                elif kind in ("textMessageEvent", "superChatEvent"):
                    details_key = "textMessageDetails" if kind == "textMessageEvent" else "superChatDetails"
                    text_key = "messageText" if kind == "textMessageEvent" else "userComment"
                    message = snippet.get(details_key, {}).get(text_key, "")
                    if message.strip():
                        rows.append((item["id"], snippet["publishedAt"], message))
            page_token = page.get("nextPageToken") or page_token
            offline = bool(page.get("offlineAt"))
            store(path, rows, removed=removed, chat_id=chat_id, page_token=page_token or "",
                  last_poll=now(), capture_status="Siaran telah berakhir." if offline else "Merekam live chat")
            if offline:
                return
            stop.wait(max(page.get("pollingIntervalMillis", 5000) / 1000, 1))
        set_state(path, capture_status="Perekaman dihentikan.")
    except ServiceError as error:
        messages = {
            "liveChatEnded": "Siaran telah berakhir.",
            "liveChatDisabled": "Kanal menonaktifkan live chat.",
            "quotaExceeded": "Kuota YouTube API habis.",
            "keyInvalid": "API key YouTube tidak valid.",
            "accessNotConfigured": "Aktifkan YouTube Data API v3 di proyek Google Cloud.",
        }
        set_state(path, capture_status=messages.get(error.reason, str(error)))
    except (KeyError, IndexError, TypeError, ValueError):
        set_state(path, capture_status="Format respons YouTube tidak dapat dibaca.")


def analyze_once(path):
    with database(path) as connection:
        rows = connection.execute("""
            SELECT id, text FROM messages WHERE amran IS NULL ORDER BY rowid LIMIT ?
        """, (BATCH_SIZE,)).fetchall()
    if rows:
        labels = [classify(text) for _, text in rows]
        with database(path) as connection:
            connection.executemany("UPDATE messages SET amran = ?, sugiono = ? WHERE id = ?", [
                (label["amran"], label["sugiono"], item[0]) for item, label in zip(rows, labels, strict=True)
            ])
            write_state(connection, analysis_status="Model aktif", last_analysis=now())
    return len(rows)


def analyze_forever(stop):
    while not stop.is_set():
        for path in (LIVE_DB, SNAPSHOT_DB):
            analyze_once(path)
        stop.wait(2)


def summary(path):
    with database(path) as connection:
        connection.execute("BEGIN")
        state = dict(connection.execute("SELECT key, value FROM state"))
        captured, pending = connection.execute(
            "SELECT COUNT(*), COUNT(*) - COUNT(amran) FROM messages"
        ).fetchone()
        candidates = {}
        for key in CANDIDATES:
            counts = dict(connection.execute(f"SELECT {key}, COUNT(*) FROM messages GROUP BY {key}"))
            candidates[key] = {label: counts.get(label, 0) for label in COUNTS}
        buckets = connection.execute("""
            SELECT strftime('%Y-%m-%dT%H:%M:00Z', published_at) AS minute,
                   SUM(amran = 'positif'), SUM(sugiono = 'positif')
            FROM messages
            WHERE amran IS NOT NULL AND minute IS NOT NULL
            GROUP BY minute
            ORDER BY minute
        """).fetchall()

    trend = []
    amran_total = sugiono_total = 0
    for minute, amran, sugiono in buckets:
        amran_total += amran
        sugiono_total += sugiono
        if amran_total + sugiono_total:
            trend.append((minute, amran_total, sugiono_total))
    return {"state": state, "captured": captured, "pending": pending,
            "candidates": candidates, "trend": trend}


if __name__ == "__main__":
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Atur YOUTUBE_API_KEY di terminal lokal untuk mulai merekam.")
    initialize(LIVE_DB)
    stop = threading.Event()
    try:
        capture(LIVE_DB, api_key, stop)
    except KeyboardInterrupt:
        set_state(LIVE_DB, capture_status="Perekaman dihentikan.")
    print(summary(LIVE_DB)["state"].get("capture_status", "Perekaman selesai."))
