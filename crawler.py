import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

KST = timezone(timedelta(hours=9))
NOW_KST = datetime.now(KST)
TODAY_STR = NOW_KST.strftime("%Y-%m-%d")
NOW_TIME = NOW_KST.strftime("%H:%M")

M, D = NOW_KST.month, NOW_KST.day
# 게시글 텍스트에 적히는 오늘 날짜 표기 패턴
TODAY_DATE_PATTERNS = [
    f"{M}월 {D}일", f"{M}월{D}일",
    f"{M}/{D}", f"{M:02d}/{D:02d}",
    f"{M}.{D}", f"{M:02d}.{D:02d}",
    f"{M}. {D}", f"{M:02d}. {D:02d}"
]

KAKAO_HOST = "pf." + "kakao" + ".com"
CHANNELS = {
    "maeil": {"name": "매일식당", "url": "https://" + KAKAO_HOST + "/_xchEJs/posts"},
    "foodwell": {"name": "푸드웰고시식당", "url": "https://" + KAKAO_HOST + "/_lxilAb/posts"},
}

def has_today_date_in_text(text):
    if not text:
        return False
    return any(p in text for p in TODAY_DATE_PATTERNS)

def extract_post_info(post_obj):
    if not isinstance(post_obj, dict):
        return "", []
    text = str(post_obj.get("contents") or post_obj.get("title") or "")
    urls = []
    for m in post_obj.get("media", []):
        if isinstance(m, dict):
            u = m.get("large_url") or m.get("origin_url") or m.get("url") or m.get("thumbnail_url")
            if isinstance(u, str) and "http" in u:
                urls.append("https:" + u if u.startswith("//") else u)
    return text, urls

def find_latest_non_pinned_post(obj):
    if isinstance(obj, dict):
        if "items" in obj and isinstance(obj["items"], list) and len(obj["items"]) > 0:
            # 고정글(pinned)을 제외한 일반 최신 게시글 우선 확인
            for item in obj["items"]:
                if isinstance(item, dict) and not item.get("pinned", False):
                    txt, urls = extract_post_info(item)
                    if urls or txt:
                        return txt, urls
            return extract_post_info(obj["items"][0])
        for v in obj.values():
            res = find_latest_non_pinned_post(v)
            if res[0] or res[1]:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_latest_non_pinned_post(item)
            if res[0] or res[1]:
                return res
    return "", []

def fetch_channel_images(page, name, url):
    post_text = ""
    captured_urls = []

    def handle_response(response):
        nonlocal post_text, captured_urls
        if captured_urls:
            return
        try:
            ctype = response.headers.get("content-type", "")
            if "json" in ctype and response.status == 200:
                txt, urls = find_latest_non_pinned_post(response.json())
                if urls:
                    post_text, captured_urls = txt, urls
        except Exception:
            pass

    page.on("response", handle_response)
    try:
        page.goto(url, wait_until="load", timeout=20000)
    except Exception:
        pass

    page.wait_for_timeout(3000)
    page.remove_listener("response", handle_response)

    # DOM에서 화면상 피드 카드의 텍스트와 이미지 함께 추출
    try:
        dom_res = page.evaluate("""() => {
            const excludeKeywords = ['profile', 'cover', 'qrcode', 'icon', 'logo', 'badge'];
            const candidates = [];
            document.querySelectorAll('img, div, span, a, figure').forEach(el => {
                const rect = el.getBoundingClientRect();
                if (rect.top > 260 && rect.width > 150 && rect.height > 80) {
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
            candidates.sort((a, b) => a.top - b.top);
            const firstSrc = candidates.length > 0 ? [candidates[0].src] : [];
            const firstTop = candidates.length > 0 ? candidates[0].top : 600;

            // 첫 번째 게시글 카드 영역의 본문 텍스트 수집
            let cardText = '';
            document.querySelectorAll('div, p, span, strong').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.top > 250 && r.top < firstTop + 250) {
                    cardText += ' ' + (el.innerText || '');
                }
            });
            return { text: cardText, urls: firstSrc };
        }""")
        if not captured_urls:
            captured_urls = dom_res["urls"]
        post_text = (post_text + " " + dom_res["text"]).strip()
    except Exception as e:
        print(f"[{name}] DOM 탐색 예외: {e}")

    print(f"[{name}] 추출텍스트샘플: {post_text[:80]} | 이미지수: {len(captured_urls)}")

    # 게시글 텍스트에 오늘 날짜가 없으면 절대 가져오지 않음
    if not has_today_date_in_text(post_text):
        print(f"[{name}] 오늘 날짜({M}월 {D}일 / {M}/{D})가 본문 텍스트에 없어 건너뜁니다.")
        return []

    return captured_urls[:1]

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
            if len(img_urls) >= 1:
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

if __name__ == "__main__":
    main()
