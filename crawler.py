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

def find_first_post_media(obj):
    """JSON 응답에서 가장 첫 번째(최신) 게시물 1개의 media 이미지만 추출"""
    if isinstance(obj, dict):
        # items 배열이 있는 경우 첫 번째 아이템(최신 글)만 확인
        if "items" in obj and isinstance(obj["items"], list) and len(obj["items"]) > 0:
            first_post = obj["items"][0]
            if isinstance(first_post, dict) and "media" in first_post:
                urls = []
                for m in first_post["media"]:
                    if isinstance(m, dict):
                        u = m.get("large_url") or m.get("origin_url") or m.get("url")
                        if isinstance(u, str) and "http" in u:
                            urls.append("https:" + u if u.startswith("//") else u)
                if urls:
                    return urls
        if "media" in obj and isinstance(obj["media"], list) and len(obj["media"]) > 0:
            urls = []
            for m in obj["media"]:
                if isinstance(m, dict):
                    u = m.get("large_url") or m.get("origin_url") or m.get("url")
                    if isinstance(u, str) and "http" in u:
                        urls.append("https:" + u if u.startswith("//") else u)
            if urls:
                return urls
        for v in obj.values():
            res = find_first_post_media(v)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_first_post_media(item)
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
                found = find_first_post_media(response.json())
                if found:
                    captured = found
        except Exception:
            pass

    page.on("response", handle_response)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(3000)
    page.remove_listener("response", handle_response)

    if not captured:
        # 첫 번째 게시물 카드(가장 위쪽 카드) 내부의 이미지들만 추출
        dom_urls = page.evaluate("""() => {
            const excludeKeywords = ['profile', 'cover', 'qrcode', 'icon', 'logo', 'badge'];
            const candidates = [];

            document.querySelectorAll('img, div, span, a, figure').forEach(el => {
                const rect = el.getBoundingClientRect();
                if (rect.top > 380 && rect.width > 120 && rect.height > 120) {
                    let src = '';
                    if (el.tagName === 'IMG') {
                        src = el.src || '';
                    } else {
                        const bg = window.getComputedStyle(el).backgroundImage;
                        if (bg && bg.startsWith('url(')) {
                            const match = bg.match(/url\\(["']?(.*?)["']?\\)/);
                            if (match && match[1]) src = match[1];
                        }
                    }
                    if (src.startsWith('http') && !excludeKeywords.some(k => src.toLowerCase().includes(k))) {
                        candidates.push({ top: rect.top, src });
                    }
                }
            });

            if (candidates.length === 0) return [];
            candidates.sort((a, b) => a.top - b.top);
            const firstPostTop = candidates[0].top;
            // 첫 번째 이미지와 세로 위치(top)가 150px 이내로 나란히 있는 같은 게시글 사진만 선택
            const samePost = candidates.filter(c => Math.abs(c.top - firstPostTop) < 150).map(c => c.src);
            return [...new Set(samePost)];
        }""")
        captured = dom_urls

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
