"""通用 HTML 解析。

刻意「不」依賴各站的 CSS class 名稱，因為那是網站改版第一個會變的東西。
改用結構性特徵：
  1. 先用 URL 形態找出商品連結
  2. 對每個商品連結，往上找「剛好只包住這一個商品連結」的最小容器
  3. 在那個容器裡找價格 / 售完標記 / 商品名

這樣即使站方換了版型、改了 class，只要商品連結格式沒變就還能跑。
"""

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

# 價格：¥123,456 / 123,456円 / 価格：123,456
PRICE_RE = re.compile(r"[¥￥]\s*([0-9][0-9,]{2,})|([0-9][0-9,]{2,})\s*円")
SOLD_OUT_WORDS = ("在庫切れ", "売り切れ", "売切れ", "完売", "SOLD OUT", "soldout", "販売終了", "入荷待ち")
TAX_INCL_WORDS = ("税込", "込)", "込）")

# ShopServe 系：商品明細頁是 /SHOP/xxxx.html
# 分類頁有兩種：/SHOP/大分類/list.html 與 /SHOP/大分類/小分類/list.html
SHOPSERVE_ITEM_RE = re.compile(r"/SHOP/(?!.*/)([^/]+)\.html$", re.I)
SHOPSERVE_CAT_RE = re.compile(r"/SHOP/(\d+)(?:/(\d+))?/list\.html$", re.I)

# FC2 カート：商品頁的網址寫法各店不一，常見這幾種
FC2_ITEM_RE = re.compile(r"[?&]pid=\d+|/ca\d+/\d+/|/no\d+/|/item/\d+", re.I)
FC2_CAT_RE = re.compile(r"[?&]ca=(\d+)")

# 明顯不是商品的連結（導覽、部落格、常見問題、購物車…）
NON_ITEM_HINTS = re.compile(
    r"(blog|faq|guide|law|privacy|contact|mail|cart|login|member|search|"
    r"sitemap|calendar|rss|feed|about|company|help)", re.I)


def soup_of(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _clean_text(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)) if node else ""


def parse_price(text: str):
    """從一段文字取價格。有多個時取「税込」附近的，否則取最大的那個
    （中古機常同時列出稅前/稅後，稅後較大且是實付金額）。"""
    if not text:
        return None
    candidates = []
    for m in PRICE_RE.finditer(text):
        raw = m.group(1) or m.group(2)
        try:
            value = int(raw.replace(",", ""))
        except ValueError:
            continue
        if value < 1000:          # 過濾掉「4ch」「8ch」之類的雜訊數字
            continue
        window = text[max(0, m.start() - 12): m.end() + 12]
        tax_incl = any(w in window for w in TAX_INCL_WORDS)
        candidates.append((tax_incl, value))
    if not candidates:
        return None
    tax_ones = [v for incl, v in candidates if incl]
    if tax_ones:
        return max(tax_ones)
    return max(v for _, v in candidates)


def is_sold_out(text: str) -> bool:
    lowered = text.lower()
    return any(w.lower() in lowered for w in SOLD_OUT_WORDS)


def find_item_links(html: str, base_url: str, kind: str):
    """回傳頁面上所有商品明細頁的絕對 URL（去重、保序）。"""
    soup = soup_of(html)
    pattern = SHOPSERVE_ITEM_RE if kind == "shopserve" else FC2_ITEM_RE
    host = urlparse(base_url).netloc
    seen, out = set(), []
    for a in soup.select("a[href]"):
        href = a["href"].strip()
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        absolute = urljoin(base_url, href)
        if urlparse(absolute).netloc != host:
            continue
        if kind == "shopserve":
            path = urlparse(absolute).path
            if not SHOPSERVE_ITEM_RE.search(path):
                continue
            if path.lower().endswith(("/list.html", "/index.html")):
                continue
        else:
            if not pattern.search(absolute):
                continue
        absolute = absolute.split("#")[0]
        if absolute not in seen:
            seen.add(absolute)
            out.append(absolute)
    return out


def sample_links(html: str, base_url: str, limit: int = 18) -> str:
    """診斷用：抓不到商品時，把頁面上的連結樣本印出來，
    才能看出商品網址到底長什麼樣（而不是坐在那邊猜正則）。"""
    soup = soup_of(html)
    seen = []
    for a in soup.select("a[href]"):
        h = (a.get("href") or "").strip()
        if h.startswith(("javascript:", "mailto:", "#")) or not h:
            continue
        h = urljoin(base_url, h).split("#")[0]
        if h not in seen:
            seen.append(h)
        if len(seen) >= limit:
            break
    return " ｜ ".join(seen)


def find_category_links(html: str, base_url: str, kind: str):
    """找出分類頁。回傳 [{url, text, top, sub}]。

    text / top / sub 是給上層判斷「這個分類裝的是實機還是配件」用的：
    兩站都把 スロット実機 和 スロットオプション 放在不同的大分類底下，
    大分類 ID 就寫在網址裡，比猜商品名可靠得多。
    """
    soup = soup_of(html)
    host = urlparse(base_url).netloc
    seen, out = set(), []
    for a in soup.select("a[href]"):
        href = a["href"].strip()
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        absolute = urljoin(base_url, href).split("#")[0]
        if urlparse(absolute).netloc != host:
            continue

        top = sub = None
        if kind == "shopserve":
            m = SHOPSERVE_CAT_RE.search(absolute)
            if not m:
                continue
            top, sub = m.group(1), m.group(2)
        else:
            # FC2 的商品頁網址也帶著 ca=（?ca=3&pid=120），要把商品頁排除掉，
            # 否則會把幾千個商品頁全部當成分類頁去翻頁。
            if not (FC2_CAT_RE.search(absolute) and not FC2_ITEM_RE.search(absolute)):
                continue

        if absolute in seen:
            continue
        seen.add(absolute)
        out.append({
            "url": absolute,
            "text": re.sub(r"\s+", " ", a.get_text(" ", strip=True))[:60],
            "top": top,
            "sub": sub,
        })
    return out


def _minimal_container(anchor, item_hrefs):
    """往上找『剛好只包住這一個商品連結』的最小容器。

    一旦某層 parent 開始包住兩個以上商品連結，就代表爬過頭到整個列表了，
    退回上一層。
    """
    node = anchor
    best = anchor
    for _ in range(8):
        node = node.parent
        if node is None or node.name in ("body", "html"):
            break
        # 注意：要算的是「幾個不同商品」，不是「幾個連結」。
        # 商品卡片幾乎都同時有圖片連結和文字連結，兩個都指向同一商品；
        # 若按連結數算，容器在卡片層就被判定為爬過頭，價格永遠抓不到。
        distinct = {
            a["href"].split("#")[0]
            for a in node.select("a[href]")
            if a.get("href") and a["href"].split("#")[0] in item_hrefs
        }
        if len(distinct) > 1:
            break
        best = node
        # 已經找到價格就可以停了，不必再往上擴
        if parse_price(_clean_text(node)) is not None:
            break
    return best


def find_item_links_by_price(html: str, base_url: str):
    """後援：不靠網址規則，改用「這個連結旁邊有沒有價格」來認商品。

    各家購物車系統的商品網址格式差很多，寫死正則很容易對不上
    （FC2 那站就是分類抓得到、商品一件都認不出來）。
    但商品在版面上一定伴隨價格，這個特徵比網址格式穩定得多。
    """
    soup = soup_of(html)
    host = urlparse(base_url).netloc
    scored = {}

    for a in soup.select("a[href]"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("javascript:", "mailto:", "#")):
            continue
        absolute = urljoin(base_url, href).split("#")[0]
        parts = urlparse(absolute)
        if parts.netloc != host:
            continue
        if NON_ITEM_HINTS.search(parts.path) or NON_ITEM_HINTS.search(parts.query):
            continue
        # 純分類連結（只有 ?ca=N）不是商品
        if FC2_CAT_RE.search(absolute) and not FC2_ITEM_RE.search(absolute):
            if not parts.path.strip("/"):
                continue

        node, price_found = a, False
        for _ in range(4):
            node = node.parent
            if node is None or node.name in ("body", "html"):
                break
            if parse_price(_clean_text(node)) is not None:
                price_found = True
                break
        if price_found and absolute not in scored:
            scored[absolute] = True

    return list(scored.keys())


def parse_list_page(html: str, page_url: str, kind: str):
    """從分類列表頁直接抽出商品（名稱/價格/售完）。

    這是主要路徑：一頁請求就拿到 40 筆，比每個商品開一次明細頁省下 95% 的請求量。
    抽不到價格的商品會標記 needs_detail，由上層決定要不要補抓明細頁。
    """
    soup = soup_of(html)
    items_abs = find_item_links(html, page_url, kind)
    if not items_abs:
        # 網址規則沒對上就改用價格特徵找，不要整頁放棄
        items_abs = find_item_links_by_price(html, page_url)
    if not items_abs:
        return []

    # 建立 href 原字串集合，供 _minimal_container 判斷
    raw_hrefs = set()
    anchors_by_abs = {}
    host_base = page_url
    for a in soup.select("a[href]"):
        href = a["href"].strip()
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        absolute = urljoin(host_base, href).split("#")[0]
        if absolute in items_abs:
            raw_hrefs.add(href.split("#")[0])
            anchors_by_abs.setdefault(absolute, []).append(a)

    results = []
    for url in items_abs:
        anchors = anchors_by_abs.get(url, [])
        if not anchors:
            continue
        # 同一商品常有「圖片連結 + 文字連結」兩個 a，取能拿到最多資訊的那個容器
        best = None
        for a in anchors:
            container = _minimal_container(a, raw_hrefs)
            text = _clean_text(container)
            price = parse_price(text)
            name = _extract_name(container, anchors)
            score = (1 if price else 0) * 2 + (1 if name else 0)
            if best is None or score > best[0]:
                best = (score, name, price, text, a, container)
        _, name, price, text, best_anchor, container = best
        results.append({
            "url": url,
            "name": name or "",
            "price": price,
            "sold_out": is_sold_out(text),
            "needs_detail": price is None or not name,
            "image": _extract_image(container, anchors, page_url,
                                    _card_scope(best_anchor, raw_hrefs)),
        })
    return results


# 圖片延遲載入時，真正的網址放在這些屬性，src 只是一張佔位小圖
IMG_ATTRS = ("data-src", "data-original", "data-lazy-src", "data-lazy", "src")
SRCSET_ATTRS = ("data-srcset", "srcset")
# 商品卡片裡除了商品照，常有「NEW」「SOLD OUT」「送料無料」之類的小圖示
# 只比對檔名，而且只放不會出現在機種名裡的字（star、mark 之類會誤傷「〇〇STAR」這種機台）
# 前後要是檔名的分隔（_ - . 或開頭），否則「arktechnico_」會被當成 ico_
ICON_HINTS = re.compile(r"(?:^|[_\-.])(icon|ico|badge|soldout|sold|spacer|blank|loading|noimage|"
                        r"no_image|nophoto|btn|button|souryou|soryo|souryo|"
                        r"ribbon|logo|ogp|side|banner|bnr)(?=$|[_\-.0-9])", re.I)
# 不放 new、tag、sale、free：實測這兩站有幾十台機台照就叫 new_pulsar、kinniku_tag


def _img_url(img, base_url: str) -> str:
    for attr in IMG_ATTRS:
        val = (img.get(attr) or "").strip()
        if val and not val.startswith("data:"):
            return urljoin(base_url, val)
    # 只有 srcset 的寫法：「a.jpg 1x, b.jpg 2x」取第一個
    for attr in SRCSET_ATTRS:
        val = (img.get(attr) or "").strip()
        first = val.split(",")[0].strip().split(" ")[0] if val else ""
        if first and not first.startswith("data:"):
            return urljoin(base_url, first)
    return ""


def _looks_like_icon(img, url: str) -> bool:
    for attr in ("width", "height"):
        val = str(img.get(attr) or "").strip().rstrip("px")
        if val.isdigit() and int(val) < 50:
            return True
    return bool(ICON_HINTS.search(url.rsplit("/", 1)[-1]))


def _card_scope(anchor, item_hrefs):
    """找圖片用的範圍：往上走到「還只包住這一個商品」的最大容器。

    跟 _minimal_container 不同，這裡找到價格不停下來 ——
    有些版型照片和價格分在卡片裡兩個並排的區塊，在價格那塊停下就看不到照片。
    """
    node = best = anchor
    for _ in range(8):
        node = node.parent
        if node is None or node.name in ("body", "html"):
            break
        distinct = {
            a["href"].split("#")[0]
            for a in node.select("a[href]")
            if a.get("href") and a["href"].split("#")[0] in item_hrefs
        }
        if len(distinct) > 1:
            break
        best = node
    return best


def _extract_image(container, anchors, base_url: str, scope=None) -> str:
    """商品照片網址：先看商品連結裡面的圖（商品卡片的照片幾乎都包在連結裡），
    再看卡片容器裡其他的圖。小圖示、佔位圖跳過。拿不到就回空字串。

    圖片網址就在已經抓下來的列表頁裡，不會為了圖片多送任何請求。
    """
    candidates = []
    for a in anchors:
        candidates.extend(a.find_all("img"))
    for box in (container, scope):
        if box is not None:
            candidates.extend(img for img in box.find_all("img") if img not in candidates)
    for img in candidates:
        url = _img_url(img, base_url)
        if url and url.startswith("http") and not _looks_like_icon(img, url):
            return url
    return ""


def _extract_name(container, anchors):
    """商品名：連結文字 > 圖片 alt。兩者都拿不到就回空字串。

    早期版本在這兩招都失敗時，會退而取「容器內最長的一行文字」。
    那一招會把版面上的區塊標題和廣告文案當成商品名撈進來
    （實際跑出來就出現了「お客様の声」和一整段配件說明）。
    寧可回空字串讓上層去抓商品明細頁，也不要猜。
    """
    for a in anchors:
        t = _clean_text(a)
        if len(t) >= 4 and not is_sold_out(t):
            return t
    for a in anchors:
        img = a.find("img")
        if img and img.get("alt") and len(img["alt"].strip()) >= 4:
            return re.sub(r"\s+", " ", img["alt"].strip())
    img = container.find("img")
    if img and img.get("alt") and len(img["alt"].strip()) >= 4:
        return re.sub(r"\s+", " ", img["alt"].strip())
    return ""


def parse_detail_page(html: str, url: str):
    """商品明細頁解析（列表頁抽不到時的後援）。"""
    soup = soup_of(html)
    name = ""
    h1 = soup.find("h1")
    if h1:
        name = _clean_text(h1)
    if not name:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            name = og["content"].strip()
    if not name and soup.title:
        name = re.split(r"[|｜\-–—]", soup.title.get_text())[0].strip()

    body_text = _clean_text(soup.body) if soup.body else ""
    # 價格優先在「カートに入れる」按鈕附近找，避免抓到「関連商品」的價格
    scope_text = body_text
    for kw in ("カートに入れる", "カートへ入れる", "購入手続き"):
        idx = body_text.find(kw)
        if idx > 0:
            scope_text = body_text[max(0, idx - 400): idx + 100]
            break

    image = ""
    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
        image = urljoin(url, og_img["content"].strip())
        # 很多店的 og:image 是整站共用的 logo（A-SLOT 就是 ogp_a_slot.png），不是商品照
        if ICON_HINTS.search(image.split("?")[0].rsplit("/", 1)[-1]):
            image = ""

    return {
        "url": url,
        "name": name,
        "image": image,
        "price": parse_price(scope_text) or parse_price(body_text),
        "sold_out": is_sold_out(body_text[:3000]),
        "needs_detail": False,
    }
