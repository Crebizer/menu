import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

KST = timezone(timedelta(hours=9))
TODAY_STR = datetime.now(KST).strftime("%Y-%m-%d")
NOW_TIME = datetime.now(KST).strftime("%H:%M")

KAKAO_HOST = "pf." + "kakao" + ".com"
CHANNELS = {
    "maeil": {"name": "매일식당", "url": "https://" + KAKAO_HOST + "/_xchEJs/posts"},
    "foodwell": {"name": "푸드웰고시식당", "url": "https://" + KAKAO_HOST + "/_lxilAb/posts"},
}

def extract_first_post_images(data):
    """카카오 채널 posts API 응답에서 가장 첫 번째(최신) 게시물의 본문 사진 2장만 추출"""
    if isinstance(data, dict):
        items = data.get("items")
        if isinstance(items, list) and len(items) > 0:
            first_post = items[0]
            urls = []
            for m in first_post.get("media", []):
                if m.get("type") == "image" or "url" in m:
                    u = m.get("large_url") or m.get("origin_url") or m.get("url")
                    if u and "kakaocdn" in u:
                        urls.append("https:" + u if u.startswith("//") else u)
            if urls:
                return urls[:2]
        for v in data.values():
            res = extract_first_post_images(v)
            if res:
                return res
    elif isinstance(data, list):
        for item in data:
            res = extract_first_post_images(item)
            if res:
                return res
    return []

def fetch_channel_images(page, url):
    captured = []

    def handle_response(response):
        nonlocal captured
        if not captured and "posts" in response.url and response.status == 200:
            try:
                if "application/json" in response.headers.get("content-type", ""):
                    captured = extract_first_post_images(response.json())
            except Exception:
                pass

    page.on("response", handle_response)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(3000)
    page.remove_listener("response", handle_response)

    # API 응답으로 못 잡았을 경우: 첫 번째 게시물 카드 내부의 본문 이미지(img_thumb 등)만 탐색
    if not captured:
        # 상단 프로필/배너(header 영역)를 제외한 본문 피드 영역(.wrap_fit_thumb, .item_feed 등)의 이미지 필터링
        imgs = page.locator("div.area_card img, div.wrap_fit_thumb img, ul.list_post img").all()
        for img in imgs:
            src = img.get_attribute("src")
            if src and "kakaocdn" in src:
                full_url = "https:" + src if src.startswith("//") else src
                if full_url not in captured:
                    captured.append(full_url)
                if len(captured) >= 2:
                    break

    return captured[:2]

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
