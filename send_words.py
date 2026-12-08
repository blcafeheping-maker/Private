"""每天從 words.json 依序取 10 個 TOEIC 單字，發送到 Telegram（文字 + 音檔）。

不重複的原理：以台灣時間計算「今天是第幾天」，第 N 天就發第 N 組 10 個字。
不需要記錄狀態，所以不會重複；某天沒跑成功的話，那 10 個字會被跳過，不會重發。

音檔：每個單字一個 MP3（單字唸兩次 + 例句），輪流使用美、英、澳、加四種口音，
和 TOEIC 聽力測驗的口音一致。先用 edge-tts（微軟語音，較自然），失敗時改用 gTTS（Google）。
音檔失敗不影響文字訊息。
"""
import asyncio
import html
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

import requests

START_DATE = date(2026, 12, 4)  # 第 1 天
WORDS_PER_DAY = 10
TAIPEI = timezone(timedelta(hours=8))
SEND_AUDIO = True  # 不想要音檔時改成 False

# (口音標籤, edge-tts 語音, gTTS 的 tld)
ACCENTS = [
    ("🇺🇸 美式", "en-US-JennyNeural", "us"),
    ("🇬🇧 英式", "en-GB-RyanNeural", "co.uk"),
    ("🇦🇺 澳式", "en-AU-NatashaNeural", "com.au"),
    ("🇨🇦 加拿大", "en-CA-LiamNeural", "ca"),
]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


# ---------- 單字 ----------

def load_words():
    with open(os.path.join(BASE_DIR, "words.json"), encoding="utf-8") as f:
        return json.load(f)


def todays_batch(words, today):
    day_index = max((today - START_DATE).days, 0)  # 第 1 天為 0
    total_days = len(words) // WORDS_PER_DAY
    round_no = day_index // total_days + 1  # 第幾輪（用完單字庫後重新開始）
    start = (day_index % total_days) * WORDS_PER_DAY
    return day_index + 1, round_no, words[start:start + WORDS_PER_DAY], total_days


def build_message(today, day_no, round_no, batch, total_days):
    e = html.escape
    lines = [f"📚 <b>TOEIC 750 每日單字</b>｜{today:%Y/%m/%d}", f"第 {day_no} 天", ""]
    if round_no > 1:
        lines.insert(2, f"🔁 單字庫已全部送完，這是第 {round_no} 輪複習")
    for i, w in enumerate(batch, 1):
        lines.append(f"<b>{i}. {e(w['word'])}</b>  {e(w['ipa'])}  <i>{e(w['pos'])}</i>")
        lines.append(f"   {e(w['zh'])}")
        lines.append(f"   ✏️ {e(w['example'])}")
        lines.append(f"   👉 {e(w['example_zh'])}")
        lines.append("")
    remaining = total_days - ((day_no - 1) % total_days) - 1
    if remaining <= 5:
        lines.append(f"⚠️ 單字庫只剩 {remaining} 天的份量，可以請 Claude 再加新單字。")
    return "\n".join(lines).strip()


# ---------- 語音 ----------

def speech_text(w):
    # 單字唸兩次，中間停頓，再唸例句
    return f"{w['word']}. ... {w['word']}. ... {w['example']}"


async def _edge(text, voice, path):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate="-10%").save(path)


def make_audio(w, accent, path):
    """產生 MP3，成功回傳使用的引擎名稱。"""
    _, voice, tld = accent
    text = speech_text(w)
    for attempt in range(3):
        try:
            asyncio.run(_edge(text, voice, path))
            if os.path.getsize(path) > 0:
                return "edge"
        except Exception as e:  # noqa: BLE001
            print(f"edge-tts 失敗（{w['word']}，第 {attempt + 1} 次）：{e}")
            time.sleep(3)
    from gtts import gTTS
    gTTS(text, lang="en", tld=tld, slow=False).save(path)
    return "gtts"


# ---------- Telegram ----------

def telegram(method, data, files=None):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    url = f"https://api.telegram.org/bot{token}/{method}"
    for attempt in range(1, 7):
        try:
            # 每次重試都要把檔案指標移回開頭
            for f in (files or {}).values():
                f[1].seek(0)
            r = requests.post(url, data=data, files=files, timeout=60)
        except (requests.ConnectionError, requests.Timeout) as e:
            if attempt == 6:
                raise RuntimeError(f"連線失敗，已重試 6 次：{e}")
            wait = 10 * attempt
            print(f"第 {attempt} 次連線失敗（{e}），{wait} 秒後重試…")
            time.sleep(wait)
            continue
        result = r.json()
        if result.get("ok"):
            return result
        if r.status_code == 429:  # 傳太快，Telegram 要求等一下
            time.sleep(result.get("parameters", {}).get("retry_after", 5) + 1)
            continue
        # token 或 chat_id 錯誤等，重試沒有用
        raise RuntimeError(f"Telegram 回傳錯誤 {r.status_code}：{result}")
    raise RuntimeError("Telegram 一直要求等待，放棄發送")


def send_text(text):
    telegram("sendMessage", {
        "chat_id": os.environ["TELEGRAM_CHAT_ID"],
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    })
    print("文字已發送")


def build_header(today, day_no, round_no, total_days):
    lines = [f"📚 <b>TOEIC 750 每日單字</b>｜{today:%Y/%m/%d}", f"第 {day_no} 天，按 ▶️ 聽發音和例句"]
    if round_no > 1:
        lines.append(f"🔁 單字庫已全部送完，這是第 {round_no} 輪複習")
    remaining = total_days - ((day_no - 1) % total_days) - 1
    if remaining <= 5:
        lines.append(f"⚠️ 單字庫只剩 {remaining} 天的份量，可以請 Claude 再加新單字。")
    return "\n".join(lines)


def build_caption(w, i, accent):
    """每個音檔下方的說明：完整的單字資訊。"""
    e = html.escape
    return "\n".join([
        f"<b>{i}. {e(w['word'])}</b>  {e(w['ipa'])}  <i>{e(w['pos'])}</i>",
        e(w["zh"]),
        f"✏️ {e(w['example'])}",
        f"👉 {e(w['example_zh'])}",
        f"🔊 {accent[0]}",
    ])


def make_audio_files(batch, day_no, tmp):
    """先把 10 個音檔都做好，全部成功才回傳；任何一個失敗就丟出例外。"""
    items, engines = [], set()
    for i, w in enumerate(batch, 1):
        accent = ACCENTS[(day_no + i) % len(ACCENTS)]  # 每天、每字輪替口音
        path = os.path.join(tmp, f"{i:02d}.mp3")
        engines.add(make_audio(w, accent, path))
        items.append((i, w, accent, path))
    print(f"音檔已產生（語音引擎：{', '.join(sorted(engines))}）")
    return items


def send_audio_group(items):
    media, files = [], {}
    try:
        for i, w, accent, path in items:
            key = f"a{i}"
            files[key] = (f"{i:02d}_{w['word']}.mp3", open(path, "rb"), "audio/mpeg")
            media.append({
                "type": "audio",
                "media": f"attach://{key}",
                "title": f"{i}. {w['word']}",
                "performer": f"TOEIC 750 · {accent[0]}",
                "caption": build_caption(w, i, accent),
                "parse_mode": "HTML",
            })
        telegram("sendMediaGroup", {
            "chat_id": os.environ["TELEGRAM_CHAT_ID"],
            "media": json.dumps(media, ensure_ascii=False),
        }, files=files)
    finally:
        for f in files.values():
            f[1].close()
    print("音檔已發送")


def main():
    today = datetime.now(TAIPEI).date()
    words = load_words()
    day_no, round_no, batch, total_days = todays_batch(words, today)
    if os.environ.get("DRY_RUN"):
        print(build_header(today, day_no, round_no, total_days))
        for i, w in enumerate(batch, 1):
            print("\n" + build_caption(w, i, ACCENTS[(day_no + i) % len(ACCENTS)]))
        return

    with tempfile.TemporaryDirectory() as tmp:
        items = None
        if SEND_AUDIO:
            try:
                items = make_audio_files(batch, day_no, tmp)
            except Exception as e:  # noqa: BLE001
                print(f"::warning::音檔產生失敗，改發純文字版：{e}")
        try:
            if items:
                # 有音檔：一則簡短標題 + 10 個音檔（每個音檔下方附完整單字與例句）
                send_text(build_header(today, day_no, round_no, total_days))
                try:
                    send_audio_group(items)
                    return
                except RuntimeError as e:
                    print(f"::warning::音檔發送失敗，改發純文字版：{e}")
            # 沒有音檔：發原本的完整文字訊息
            send_text(build_message(today, day_no, round_no, batch, total_days))
        except RuntimeError as e:
            sys.exit(str(e))


if __name__ == "__main__":
    main()
