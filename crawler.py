import os
import json
import base64
import requests
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

KST = timezone(timedelta(hours=9))
TODAY_STR = datetime.now(KST).strftime("%Y-%m-%d")

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
TG_BOT_TOKEN = os.environ["TG_BOT_TOKEN"].strip()
TG_CHAT_ID = os.environ["TG_CHAT_ID"].strip()

KAKAO_BASE = "https://" + "pf." + "https://kakao.com"
CHANNELS = {
    "maeil": {"name": "매일식당", "url": KAKAO_BASE + "_xchEJs"},
    "foodwell": {"name": "푸드웰고시식당", "url": KAKAO_BASE + "_lxilAb"},
}

def extract_post_images(data, urls=None):
    if urls is None:
        urls = []
    if isinstance(data, dict):
        if "media" in data and isinstance(data["media"], list):
            for m in data["media"]:
                u = m.get("url") or m.get("origin_url") or m.get("large_url")
                if u and "kakaocdn.net" in u:
                    urls.append(u)
            if urls:
                return urls
        for v in data.values():
            res = extract_post_images(v, urls)
            if res:
                return res
    elif isinstance(data, list):
        for item in data:
            res = extract_post_images(item, urls)
            if res:
                return res
    return urls

def fetch_channel_images(page, url):
    captured = []
    def handle_response(response):
        nonlocal captured
        if not captured and "posts" in response.url and response.status == 200:
            try:
                captured = extract_post_images(response.json())
            except Exception:
                pass

    page.on("response", handle_response)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(2000)
    page.remove_listener("response", handle_response)

    if not captured:
        for img in page.locator("img").all():
            src = img.get_attribute("src")
            if src and "kakaocdn.net" in src and "profile" not in src:
                captured.append(src)
                if len(captured) >= 2:
                    break
    return [("https:" + u if u.startswith("//") else u) for u in captured[:2]]

def ocr_with_gemini(image_urls, restaurant_name):
    parts = [{
        "text": (
            f"이 이미지들은 '{restaurant_name}'의 오늘 식단표입니다. "
            "첫 번째 이미지는 점심, 두 번째 이미지는 저녁 메뉴입니다(1장뿐이면 내용에서 점심/저녁을 구분하세요). "
            "사진 속 식단 메뉴 이름만 정확하게 텍스트로 추출해서 반드시 아래 형식 그대로만 출력하세요. 다른 설명은 쓰지 마세요.\n\n"
            "[점심]\n메뉴1\n메뉴2\n...\n\n[저녁]\n메뉴1\n메뉴2\n..."
        )
    }]
    for img_url in image_urls:
        img_bytes = requests.get(img_url).content
        b64 = base64.b64encode(img_bytes).decode("utf-8")
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})

    gemini_host = "generativelanguage." + "googleapis.com"
    api_url = f"https://{gemini_host}/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    res = requests.post(api_url, json={"contents": [{"parts": parts}]}).json()
    return res["candidates"][0]["content"]["parts"][0]["text"].strip()

def send_telegram_review(rest_id, rest_name, ocr_text, img_urls):
    tg_host = "api." + "telegram.org"
    tg_base = f"https://{tg_host}/bot{TG_BOT_TOKEN}"

    media = [{"type": "photo", "media": u} for u in img_urls]
    requests.post(f"{tg_base}/sendMediaGroup", json={
        "chat_id": TG_CHAT_ID,
        "media": media
    })

    msg_text = f"📌 [{rest_name}] ({TODAY_STR})\n\n{ocr_text}"
    reply_markup = {
        "inline_keyboard": [[
            {"text": "✅ 그대로 게시", "callback_data": f"publish:{rest_id}:{TODAY_STR}"}
        ]]
    }
    requests.post(f"{tg_base}/sendMessage", json={
        "chat_id": TG_CHAT_ID,
        "text": msg_text,
        "reply_markup": reply_markup
    })

def main():
    data_path = f"data/{TODAY_STR}.json"
    existing_data = {}
    if os.path.exists(data_path):
        with open(data_path, "r", encoding="utf-8") as f:
            existing_data = json.load(f)

    state_path = "data/.sent_state.json"
    sent_state = {}
    if os.path.exists(state_path):
        with open(state_path, "r", encoding="utf-8") as f:
            sent_state = json.load(f)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        for rest_id, info in CHANNELS.items():
            if rest_id in existing_data or sent_state.get(TODAY_STR, {}).get(rest_id):
                continue

            img_urls = fetch_channel_images(page, info["url"])
            if len(img_urls) >= 2:
                ocr_text = ocr_with_gemini(img_urls, info["name"])
                send_telegram_review(rest_id, info["name"], ocr_text, img_urls)
                sent_state.setdefault(TODAY_STR, {})[rest_id] = True

        browser.close()

    os.makedirs("data", exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(sent_state, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
