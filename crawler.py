import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

KST = timezone(timedelta(hours=9))
NOW_KST = datetime.now(KST)
TODAY_STR = NOW_KST.strftime("%Y-%m-%d")
NOW_TIME = NOW_KST.strftime("%H:%M")

KAKAO_HOST = "pf." + "kakao" + ".com"
CHANNELS = {
    "maeil": {"name": "매일식당", "url": "https://" + KAKAO_HOST + "/_xchEJs/posts"},
    "foodwell": {"name": "푸드웰고시식당", "url": "https://" + KAKAO_HOST + "/_lxilAb/posts"},
}

def extract_urls_from_post(post_obj):
    urls = []
    if not isinstance(post_obj, dict):
        return urls
    for m in post_obj.get("media", []):
        if isinstance(m, dict):
            u = m.get("large_url") or m.get("origin_url") or m.get("url") or m.get("thumbnail_url")
            if isinstance(u, str) and "http" in u:
                urls.append("https:" + u if u.startswith("//") else u)
    return urls

def find_first_post_images(obj):
    if isinstance(obj, dict):
        if "items" in obj and isinstance(obj["items"], list) and len(obj["items"]) > 0:
            urls = extract_urls_from_post(obj["items"][0])
            if urls:
                return urls
        if "media" in obj and isinstance(obj["media"], list):
            urls = extract_urls_from_post(obj)
            if urls:
                return urls
        for v in obj.values():
            res = find_first_post_images(v)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_first_post_images(item)
            if res:
                return res
    return []

def fetch_channel_images(page, name, url):
    captured_urls = []

    def handle_response(response):
        nonlocal captured_urls
        if captured_urls:
            return
        try:
            ctype = response.headers.get("content-type", "")
            if "json" in ctype and response.status == 200:
                urls = find_first_post_images(response.json())
                if urls:
                    print(f"[{name}] JSON API 추출 성공: {urls}")
                    captured_urls = urls
        except Exception:
            pass

    page.on("response", handle_response)
    try:
        page.goto(url, wait_until="load", timeout=20000)
    except Exception as e:
        print(f"[{name}] 이동 알림: {e}")

    page.wait_for_timeout(3000)
    page.remove_listener("response", handle_response)

    if not captured_urls:
        try:
            dom_urls = page.evaluate("""() => {
                const excludeKeywords = ['profile', 'cover', 'qrcode', 'icon', 'logo', 'badge'];
                const candidates = [];
                document.querySelectorAll('img, div, span, a, figure').forEach(el => {
                    const rect = el.getBoundingClientRect();
                    if (rect.top > 350 && rect.width > 120 && rect.height > 120) {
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
                const samePost = candidates.filter(c => Math.abs(c.top - firstPostTop) < 150).map(c => c.src);
                return [...new Set(samePost)];
            }""")
            print(f"[{name}] DOM 추출 결과: {dom_urls}")
            captured_urls = dom_urls
        except Exception as e:
            print(f"[{name}] DOM 탐색 예외: {e}")

    return captured_urls[:2]

def main():
    os.makedirs("data", exist_ok=True)
    data_path = f"data/{TODAY_STR}.json"
    existing_data = {}
    if os.path.exists(data_path):
        with open(data_path, "r", encoding="utf-8") as f:
            existing_data = json.load(f)

    if all(rest_id in existing_data and existing_data[rest_id].get("lunch") for rest_id in CHANNELS):
        print("매일식당과 푸드웰 모두 오늘 메뉴 수집이 완료되어 종료합니다.")
        return

    updated = False
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 1600})

        for rest_id, info in CHANNELS.items():
            if rest_id in existing_data and existing_data[rest_id].get("lunch"):
                continue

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
        print(f"저장 완료: {data_path}")
    else:
        print("추출된 이미지가 없어 파일을 저장하지 않았습니다.")

if __name__ == "__main__":
    main()
