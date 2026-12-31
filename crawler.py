import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

KST = timezone(timedelta(hours=9))
NOW_KST = datetime.now(KST)
TODAY_STR = NOW_KST.strftime("%Y-%m-%d")
NOW_TIME = NOW_KST.strftime("%H:%M")

M, D = NOW_KST.month, NOW_KST.day
TODAY_KEYWORDS = [
    f"{M}월 {D}일", f"{M}월{D}일",
    f"{M}/{D}", f"{M:02d}/{D:02d}",
    f"{M}.{D}", f"{M:02d}.{D:02d}",
    "방금", "분 전", "시간 전"
]

KAKAO_HOST = "pf." + "kakao" + ".com"
CHANNELS = {
    "maeil": {"name": "매일식당", "url": "https://" + KAKAO_HOST + "/_xchEJs/posts"},
    "foodwell": {"name": "푸드웰고시식당", "url": "https://" + KAKAO_HOST + "/_lxilAb/posts"},
}

def is_today_post(text):
    if not text:
        return False
    return any(k in text for k in TODAY_KEYWORDS)

def find_first_post_data(obj):
    """JSON 응답에서 가장 첫 번째(최신) 게시물의 본문 텍스트, 작성일, media 이미지 추출"""
    if isinstance(obj, dict):
        if "items" in obj and isinstance(obj["items"], list) and len(obj["items"]) > 0:
            first_post = obj["items"][0]
            if isinstance(first_post, dict):
                ts = first_post.get("published_at") or first_post.get("created_at")
                is_created_today = False
                if isinstance(ts, (int, float)) and ts > 1000000000:
                    dt = datetime.fromtimestamp(ts / 1000.0 if ts > 1e11 else ts, KST)
                    if dt.strftime("%Y-%m-%d") == TODAY_STR:
                        is_created_today = True

                content_text = str(first_post.get("contents") or first_post.get("title") or "")
                urls = []
                for m in first_post.get("media", []):
                    if isinstance(m, dict):
                        u = m.get("large_url") or m.get("origin_url") or m.get("url")
                        if isinstance(u, str) and "http" in u:
                            urls.append("https:" + u if u.startswith("//") else u)
                if urls:
                    return (is_created_today or is_today_post(content_text)), urls
        for v in obj.values():
            res = find_first_post_data(v)
            if res[1]:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_first_post_data(item)
            if res[1]:
                return res
    return False, []

def fetch_channel_images(page, name, url):
    is_today = False
    captured_urls = []

    def handle_response(response):
        nonlocal is_today, captured_urls
        if captured_urls:
            return
        try:
            ctype = response.headers.get("content-type", "")
            if "json" in ctype and response.status == 200:
                valid_today, urls = find_first_post_data(response.json())
                if urls:
                    is_today, captured_urls = valid_today, urls
        except Exception:
            pass

    page.on("response", handle_response)
    page.goto(url, wait_until="networkidle")
    page.wait_for_timeout(3000)
    page.remove_listener("response", handle_response)

    if not captured_urls:
        dom_res = page.evaluate("""() => {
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
            if (candidates.length === 0) return { text: '', urls: [] };
            candidates.sort((a, b) => a.top - b.top);
            const firstPostTop = candidates[0].top;
            const samePost = candidates.filter(c => Math.abs(c.top - firstPostTop) < 150).map(c => c.src);
            
            let postText = '';
            document.querySelectorAll('div, p, span').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.top > 320 && r.top < firstPostTop + 300) {
                    postText += ' ' + (el.innerText || '');
                }
            });
            return { text: postText, urls: [...new Set(samePost)] };
        }""")
        is_today = is_today_post(dom_res["text"])
        captured_urls = dom_res["urls"]

    if not is_today:
        print(f"[{name}] 오늘({TODAY_STR}) 게시물이 아직 확인되지 않아 대기합니다.")
        return []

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

if __name__ == "__main__":
    main()
