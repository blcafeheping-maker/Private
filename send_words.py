"""每天從 words.json 依序取 10 個 TOEIC 單字，發送到 Telegram。

不重複的原理：以台灣時間計算「今天是第幾天」，第 N 天就發第 N 組 10 個字。
不需要記錄狀態，所以不會重複；某天沒跑成功的話，那 10 個字會被跳過，不會重發。
"""
import html
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

START_DATE = date(2026, 12, 4)  # 第 1 天（今天手動測試收到第 1 天，明天起自動發第 2 天）
WORDS_PER_DAY = 10
TAIPEI = timezone(timedelta(hours=8))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_words():
    with open(os.path.join(BASE_DIR, "words.json"), encoding="utf-8") as f:
        return json.load(f)


def todays_batch(words, today):
    day_index = (today - START_DATE).days  # 第 1 天為 0
    if day_index < 0:
        day_index = 0
    total_days = len(words) // WORDS_PER_DAY
    round_no = day_index // total_days + 1  # 第幾輪（用完單字庫後重新開始）
    start = (day_index % total_days) * WORDS_PER_DAY
    return day_index + 1, round_no, words[start:start + WORDS_PER_DAY], total_days


def build_message(today, day_no, round_no, batch, total_days):
    e = html.escape
    lines = [
        f"📚 <b>TOEIC 750 每日單字</b>｜{today:%Y/%m/%d}",
        f"第 {day_no} 天",
        "",
    ]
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


def send(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with urllib.request.urlopen(url, data=data, timeout=30) as r:
        result = json.load(r)
    if not result.get("ok"):
        sys.exit(f"Telegram 回傳錯誤：{result}")
    print("已發送")


def main():
    today = datetime.now(TAIPEI).date()
    words = load_words()
    day_no, round_no, batch, total_days = todays_batch(words, today)
    text = build_message(today, day_no, round_no, batch, total_days)
    if os.environ.get("DRY_RUN"):
        print(text)
        return
    send(text)


if __name__ == "__main__":
    main()
