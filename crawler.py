import os
import re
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

def find_post_media_in_json(obj):
    """모든 JSON 응답에서 가장 최신 게시물의 media 이미지 리스트만 추출"""
    if isinstance(obj, dict):
        if "media" in obj and isinstance(obj["media"], list) and len(obj["media"]) > 0:
            urls = []
            for m in obj["media"]:
                if isinstance(m, dict):
                    u = m.get("large_url") or m.get("origin_url") or m.get("url") or m.get("thumbnail_url")
                    if isinstance(u, str) and ("cdn" in u or "http" in u):
                        urls.append("https:" + u if u.startswith("//") else u)
            if urls:
                return urls[:2]
        for v in obj.values():
            res = find_post_media_in_json(v)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_post_media_in_json(item)
            if res:
                return res
    return []

def fetch_channel_images(page, name, url):
    captured = []

    def handle_response(response):
        nonlocal captured
        if captured:
            return
        try:
            ctype = response.headers.get("content-type", "")
            if "json" in ctype and response.status == 200:
                data = response.json()
                found = find_post_media_in_json(data)
                if found:
                    print(f"[{name}] JSON API에서 이미지 추출 성공: {found}")
                    captured = found
        except Exception:
            pass

    page.on("response", handle_response)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(3000)
    page.remove_listener("response", handle_response)

    # JSON에서 못 잡았을 경우: 상단 프로필(y < 380)을 제외한 피드 영역의 img 및 background-image 추출
    if not captured:
        dom_urls = page.evaluate("""() => {
            const results = [];
            const excludeKeywords = ['profile', 'cover', 'qrcode', 'icon', 'logo', 'badge'];
            
            // 1. 일반 img 태그 검사
            document.querySelectorAll('img').forEach(el => {
                const rect = el.getBoundingClientRect();
                const src = el.src || '';
                if (rect.top > 380 && rect.width > 120 && src.startsWith('http')) {
                    if (!excludeKeywords.some(k => src.toLowerCase().includes(k))) {
                        results.push(src);
                    }
                }
            });

            // 2. CSS background-image 요소 검사 (카카오 채널 피드 썸네일 방식)
            document.querySelectorAll('div, span, a, figure').forEach(el => {
                const rect = el.getBoundingClientRect();
                if (rect.top > 380 && rect.width > 120 && rect.height > 120) {
                    const bg = window.getComputedStyle(el).backgroundImage;
                    if (bg && bg.startsWith('url(')) {
                        const match = bg.match(/url\\(["']?(.*?)["']?\\)/);
                        if (match && match[1] && match[1].startsWith('http')) {
                            const src = match[1];
                            if (!excludeKeywords.some(k => src.toLowerCase().includes(k))) {
                                results.push(src);
                            }
                        }
                    }
                }
            });

            return [...new Set(results)];
        }""")
        print(f"[{name}] DOM 탐색 결과: {dom_urls}")
        captured = dom_urls[:2]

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
        page = browser.new_page(viewport={"width": 1280, "height": 1600})

        for rest_id, info in CHANNELS.items():
            img_urls = fetch_channel_images(page, info["name"], info["url"])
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
