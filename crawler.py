import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

KST = timezone(timedelta(hours=9))
TODAY_STR = datetime.now(KST).strftime("%Y-%m-%d")
NOW_TIME = datetime.now(KST).strftime("%H:%M")

KAKAO_HOST = "pf." + "kakao" + ".com"
CHANNELS = {
    "maeil": {"name": "매일식당", "url": "https://" + KAKAO_HOST + "/_xchEJs"},
    "foodwell": {"name": "푸드웰고시식당", "url": "https://" + KAKAO_HOST + "/_lxilAb"},
}

def extract_post_images(data, urls=None):
    if urls is None:
        urls = []
    if isinstance(data, dict):
        if "media" in data and isinstance(data["media"], list):
            for m in data["media"]:
                u = m.get("url") or m.get("origin_url") or m.get("large_url")
                if u and "kakaocdn" in u:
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
            if src and "kakaocdn" in src and "profile" not in src:
                captured.append(src)
                if len(captured) >= 2:
                    break
    return [("https:" + u if u.startswith("//") else u) for u in captured[:2]]

def main():
    os.makedirs("data", exist_ok=True)
    data_path = f"data/{TODAY_STR}.json"
    existing_data = {}
    if os.path.exists(data_path):
        with open(data_path, "r", encoding="utf-8") as f:
            existing_data = json.load(f)

    updated = False
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        for rest_id, info in CHANNELS.items():
            if rest_id in existing_data and existing_data[rest_id].get("lunch"):
                continue

            img_urls = fetch_channel_images(page, info["url"])
            if len(img_urls) >= 2:
                existing_data[rest_id] = {
                    "type": "image",
                    "lunch": img_urls[0],
                    "dinner": img_urls[1],
                    "updated_at": NOW_TIME
                }
                updated = True
            elif len(img_urls) == 1:
                existing_data[rest_id] = {
                    "type": "image",
                    "lunch": img_urls[0],
                    "dinner": "",
                    "updated_at": NOW_TIME
                }
                updated = True

        browser.close()

    if updated:
        with open(data_path, "w", encoding="utf-8") as f:
            json.dump(existing_data, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
