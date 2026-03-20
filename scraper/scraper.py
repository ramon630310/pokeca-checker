"""
ポケカ買取価格スクレイパー
各ショップの買取ページから未開封BOXの価格を取得し data/prices.json に出力する
"""

import json
import re
import time
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ── ロガー設定 ────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger(__name__)

JST = timezone(timedelta(hours=9))

DATA_DIR = Path(__file__).parent.parent / "data"
PRODUCTS_FILE = DATA_DIR / "products.json"
PRICES_FILE = DATA_DIR / "prices.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en-US;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ユーティリティ
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

session = requests.Session()
session.headers.update(HEADERS)


def get_soup(url: str, params: dict | None = None) -> BeautifulSoup | None:
    try:
        r = session.get(url, params=params, timeout=20)
        r.raise_for_status()
        r.encoding = r.apparent_encoding
        return BeautifulSoup(r.text, "lxml")
    except Exception as e:
        log.warning(f"GET失敗 {url}: {e}")
        return None


def parse_price(text: str) -> int | None:
    """'¥1,234' '1234円' '23,200円' などから整数を返す。範囲 (a–b) は最大値を返す"""
    if not text:
        return None
    text = str(text)
    # 範囲価格 (例: ¥100 – ¥10,000) → 最大値を採用
    nums = re.findall(r"[\d,]+", text)
    if not nums:
        return None
    vals = [int(n.replace(",", "")) for n in nums if n.replace(",", "").isdigit()]
    return max(vals) if vals else None


def normalize(text: str) -> str:
    """比較用に正規化: 全角→半角, 記号除去, 小文字化"""
    text = text.lower()
    # 全角英数を半角に
    text = text.translate(str.maketrans(
        "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"
        "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
        "０１２３４５６７８９",
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "0123456789"
    ))
    text = re.sub(r"[「」『』【】（）()　\s・ー―]", "", text)
    return text


def extract_keywords(name: str) -> list[str]:
    """商品名から照合用のキーワードを抽出する"""
    # 括弧内の内容を抽出
    brackets = re.findall(r"[「『【(（](.+?)[」』】)）]", name)
    kw = brackets.copy()
    # 数字+英字の組み合わせ (例: 151, SV2a)
    kw += re.findall(r"\d+", name)
    kw += re.findall(r"[A-Za-z]+\d*", name)
    # 4文字以上の日本語キーワード
    kw += re.findall(r"[\u3041-\u9fff]{4,}", name)
    return [k for k in kw if k]


def match_product(shop_name: str, products: list) -> tuple[str, int] | None:
    """
    ショップの商品名から products.json の商品を特定する。
    一致した場合は (product_id, score) を返す。
    """
    shop_n = normalize(shop_name)

    best_id, best_score = None, 0
    for p in products:
        p_n = normalize(p["name"])

        # 完全一致
        if p_n == shop_n:
            return (p["id"], 100)

        # 相互部分一致
        score = 0
        if p_n in shop_n:
            score = max(score, 80)
        if shop_n in p_n:
            score = max(score, 80)

        # キーワード一致スコア
        kws = extract_keywords(p["name"])
        if kws:
            hits = sum(1 for kw in kws if normalize(kw) in shop_n)
            kw_score = int(hits / len(kws) * 70)
            score = max(score, kw_score)

        if score > best_score and score >= 40:
            best_score = score
            best_id = p["id"]

    return (best_id, best_score) if best_id else None


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 各ショップスクレイパー
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# ── 1. 森森 ──────────────────────────────────────────
def scrape_morimori(products: list) -> dict:
    """
    URL: https://www.morimori-kaitori.jp/category/0112
    価格表示: "通常買取価格: X,XXX円"
    """
    BASE_URL = "https://www.morimori-kaitori.jp/category/0112"
    results = {}
    page = 1
    while True:
        url = f"{BASE_URL}?page={page}" if page > 1 else BASE_URL
        soup = get_soup(url)
        if not soup:
            break

        items = soup.select("article, .item, .product, li.product-item")
        if not items:
            # フォールバック: すべての <h5>/<h4>/<h3> を試す
            items = soup.select("h5, h4, h3")

        found = 0
        for item in items:
            name_el = item.select_one("a, h5, h4, h3") or item
            name = name_el.get_text(strip=True)
            if not name or "ポケモン" not in name and "pokemon" not in name.lower():
                continue

            # 価格テキストを探す
            text = item.get_text(" ", strip=True)
            # "通常買取価格: 23,200円" 形式
            price_match = re.search(r"通常買取価格\D*([\d,]+)円", text)
            if not price_match:
                price_match = re.search(r"買取価格\D*([\d,]+)円", text)
            if not price_match:
                continue

            price = parse_price(price_match.group(1))
            matched = match_product(name, products)
            if matched and price:
                results[matched[0]] = price
                found += 1

        log.info(f"  森森 p{page}: {found}件マッチ")
        # 次ページ判定
        next_link = soup.select_one("a[rel='next'], .pagination .next, a.next")
        if not next_link or found == 0:
            break
        page += 1
        time.sleep(1)

    return results


# ── 2. ホムラ ────────────────────────────────────────
def scrape_homura(products: list) -> dict:
    """
    URL: https://kaitori-homura.com/products?q[product_sub_category_id_eq]=131
    価格表示: "買取金額（税込）XXX,XXX円"
    """
    URL = "https://kaitori-homura.com/products"
    params = {
        "q[product_sub_category_id_eq]": "131",
        "q[product_sub_category_product_category_id_eq]": "14",
    }
    results = {}
    page = 1
    while True:
        p = {**params, "page": page}
        soup = get_soup(URL, params=p)
        if not soup:
            break

        # 商品ブロックを探す
        items = soup.select(".product-item, article, .item, tr")
        found = 0
        for item in items:
            text = item.get_text(" ", strip=True)
            if "ポケモン" not in text and "pokemon" not in text.lower():
                continue

            # 商品名
            name_el = item.select_one("h2, h3, h4, a")
            if not name_el:
                continue
            name = name_el.get_text(strip=True)

            # 価格
            price_match = re.search(r"買取金額[^\d]*([\d,]+)円", text)
            if not price_match:
                price_match = re.search(r"([\d,]{4,})円", text)
            if not price_match:
                continue
            price = parse_price(price_match.group(1))

            matched = match_product(name, products)
            if matched and price:
                results[matched[0]] = price
                found += 1

        log.info(f"  ホムラ p{page}: {found}件マッチ")
        next_link = soup.select_one("a[rel='next'], .next_page")
        if not next_link or page > 20:
            break
        page += 1
        time.sleep(1)

    return results


# ── 3. 一丁目 ────────────────────────────────────────
def scrape_icchome(products: list) -> dict:
    """
    URL: https://www.1-chome.com/ (ポケモンBOX買取ページを探す)
    """
    results = {}
    # トップページからポケモンBOX買取ページのURLを探す
    soup = get_soup("https://www.1-chome.com/")
    if not soup:
        return results

    pokemon_url = None
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(strip=True)
        if "pokemon" in href.lower() or "ポケモン" in text or "kaitori" in href.lower():
            if href.startswith("http"):
                pokemon_url = href
            else:
                pokemon_url = "https://www.1-chome.com" + href
            break

    if not pokemon_url:
        log.warning("  一丁目: ポケモンBOXページが見つかりませんでした")
        return results

    soup = get_soup(pokemon_url)
    if not soup:
        return results

    found = 0
    for item in soup.select("tr, .item, article, li"):
        text = item.get_text(" ", strip=True)
        if "ポケモン" not in text:
            continue
        name_el = item.select_one("a, td, h3, h4")
        if not name_el:
            continue
        name = name_el.get_text(strip=True)
        price_match = re.search(r"([\d,]{4,})円", text)
        if not price_match:
            continue
        price = parse_price(price_match.group(1))
        matched = match_product(name, products)
        if matched and price:
            results[matched[0]] = price
            found += 1

    log.info(f"  一丁目: {found}件マッチ")
    return results


# ── 4. 商店 ──────────────────────────────────────────
def scrape_shoten(products: list) -> dict:
    """
    URL: https://www.kaitorishouten-co.jp/kaden (403の場合はスキップ)
    """
    URL = "https://www.kaitorishouten-co.jp/kaden"
    results = {}
    soup = get_soup(URL)
    if not soup:
        log.warning("  商店: ページ取得失敗 (403など)")
        return results

    found = 0
    for item in soup.select("tr, .item, article"):
        text = item.get_text(" ", strip=True)
        if "ポケモン" not in text:
            continue
        name_el = item.select_one("td, a, h3")
        if not name_el:
            continue
        name = name_el.get_text(strip=True)
        price_match = re.search(r"([\d,]{4,})円", text)
        if not price_match:
            continue
        price = parse_price(price_match.group(1))
        matched = match_product(name, products)
        if matched and price:
            results[matched[0]] = price
            found += 1

    log.info(f"  商店: {found}件マッチ")
    return results


# ── 5. ルデヤ ────────────────────────────────────────
def scrape_rudeya(products: list) -> dict:
    """
    URL: https://kaitori-rudeya.com/category/detail/114
    構造: <a href="/product/item/ID">商品名</a>  <span>X,XXX円</span>
    """
    BASE_URL = "https://kaitori-rudeya.com/category/detail/114"
    results = {}
    page = 1

    while True:
        url = f"{BASE_URL}?page={page}" if page > 1 else BASE_URL
        soup = get_soup(url)
        if not soup:
            break

        # 商品リンクを取得
        product_links = soup.select("a[href*='/product/item/']")
        if not product_links:
            break

        found = 0
        for link in product_links:
            name = link.get_text(strip=True)
            if not name:
                continue

            # 親要素から価格を探す
            parent = link.parent
            for _ in range(4):  # 最大4階層上まで探す
                if parent is None:
                    break
                price_spans = parent.find_all("span", string=re.compile(r"[\d,]+円"))
                if price_spans:
                    price = parse_price(price_spans[-1].get_text(strip=True))
                    matched = match_product(name, products)
                    if matched and price:
                        results[matched[0]] = price
                        found += 1
                    break
                parent = parent.parent

        log.info(f"  ルデヤ p{page}: {found}件マッチ")
        # ページネーション
        next_link = soup.select_one(".pagination_active + a, a.pagination_inactive")
        if not next_link or page > 20:
            break
        page += 1
        time.sleep(1)

    return results


# ── 6. 海峡 (モバイル一番) ──────────────────────────
def scrape_kaikyo(products: list) -> dict:
    """
    URL: https://www.mobile-ichiban.com/Prod/3/
    構造: <div class="item_title">商品名</div> ... ¥X,XXX
    """
    BASE_URL = "https://www.mobile-ichiban.com/Prod/3/"
    results = {}
    page = 1

    while True:
        url = f"{BASE_URL}{page}/" if page > 1 else BASE_URL
        soup = get_soup(url)
        if not soup:
            break

        # item_title で商品名を取得
        titles = soup.select(".item_title, .product-name, .item-name")
        if not titles:
            # フォールバック: テキストに価格を含む div を探す
            titles = [div for div in soup.select("div")
                      if div.get_text() and "¥" in div.get_text() and "ポケモン" in div.get_text()]

        found = 0
        for title_el in titles:
            name = title_el.get_text(strip=True)
            if "ポケモン" not in name:
                continue
            # 近接要素から価格を探す
            container = title_el.parent
            for _ in range(5):
                if container is None:
                    break
                text = container.get_text(" ")
                price_match = re.search(r"¥([\d,]+)", text)
                if price_match:
                    price = parse_price(price_match.group(1))
                    matched = match_product(name, products)
                    if matched and price:
                        results[matched[0]] = price
                        found += 1
                    break
                container = container.parent

        log.info(f"  海峡 p{page}: {found}件マッチ")
        next_link = soup.select_one("a[rel='next'], .page-next, a.next")
        if not next_link or page > 20:
            break
        page += 1
        time.sleep(1)

    return results


# ── 7. ソムリエ ──────────────────────────────────────
def scrape_sommelier(products: list) -> dict:
    """
    URL: https://somurie-kaitori.com/products
    React (Ant Design) アプリ → Playwright でレンダリング
    """
    results = {}
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout
    except ImportError:
        log.warning("  ソムリエ: playwright 未インストール")
        return results

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_extra_http_headers(HEADERS)
        try:
            page.goto("https://somurie-kaitori.com/products", timeout=30000)
            page.wait_for_load_state("networkidle", timeout=20000)

            # 無限スクロール対応: 数回スクロール
            for _ in range(5):
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                time.sleep(1.5)

            content = page.content()
        except PwTimeout:
            log.warning("  ソムリエ: タイムアウト")
            browser.close()
            return results
        browser.close()

    soup = BeautifulSoup(content, "lxml")
    found = 0
    # Ant Design テーブル行 or カードを探す
    for item in soup.select("tr, .ant-card, .product-item, li"):
        text = item.get_text(" ", strip=True)
        if "ポケモン" not in text:
            continue
        name_el = item.select_one("td:first-child, .ant-card-meta-title, a, h3")
        if not name_el:
            continue
        name = name_el.get_text(strip=True)
        price_match = re.search(r"([\d,]{4,})円?", text)
        if not price_match:
            continue
        price = parse_price(price_match.group(1))
        matched = match_product(name, products)
        if matched and price:
            results[matched[0]] = price
            found += 1

    log.info(f"  ソムリエ: {found}件マッチ")
    return results


# ── 8. ラントゥ ──────────────────────────────────────
def scrape_lantoo(products: list) -> dict:
    """
    URL: https://runto666.com/product-category/card/
    構造: WooCommerce
      <h2 class="woocommerce-loop-product__title">商品名</h2>
      <span class="price">¥X,XXX</span> (または範囲 ¥A – ¥B)
    ページ数: ~10ページ
    """
    BASE_URL = "https://runto666.com/product-category/card/page/{}/"
    results = {}

    for page in range(1, 15):
        url = f"https://runto666.com/product-category/card/" if page == 1 else BASE_URL.format(page)
        soup = get_soup(url)
        if not soup:
            break

        items = soup.select("li.product, article.product")
        if not items:
            break

        found = 0
        for item in items:
            name_el = item.select_one(".woocommerce-loop-product__title, h2, h3")
            price_el = item.select_one(".price")
            if not name_el or not price_el:
                continue

            name = name_el.get_text(strip=True)
            if "ポケモン" not in name:
                continue

            price = parse_price(price_el.get_text(strip=True))
            matched = match_product(name, products)
            if matched and price:
                results[matched[0]] = price
                found += 1

        log.info(f"  ラントゥ p{page}: {found}件マッチ (全{len(items)}商品)")

        # 次ページがなければ終了
        next_link = soup.select_one("a.next.page-numbers")
        if not next_link:
            break
        time.sleep(1)

    return results


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ショップ一覧
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SHOP_SCRAPERS = [
    ("morimori",  "森森",  scrape_morimori),
    ("homura",    "ホムラ", scrape_homura),
    ("icchome",   "一丁目", scrape_icchome),
    ("shoten",    "商店",  scrape_shoten),
    ("rudeya",    "ルデヤ", scrape_rudeya),
    ("kaikyo",    "海峡",  scrape_kaikyo),
    ("sommelier", "ソムリエ", scrape_sommelier),
    ("lantoo",    "ラントゥ", scrape_lantoo),
]


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# メイン
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def load_products() -> list:
    with open(PRODUCTS_FILE, encoding="utf-8") as f:
        return json.load(f)


def main():
    products = load_products()
    log.info(f"商品数: {len(products)}")

    # 既存 prices.json を読み込みベースにする
    if PRICES_FILE.exists():
        with open(PRICES_FILE, encoding="utf-8") as f:
            prices = json.load(f)
    else:
        prices = {}

    for shop_id, shop_name, scrape_fn in SHOP_SCRAPERS:
        log.info(f"=== {shop_name} ({shop_id}) ===")
        try:
            shop_results = scrape_fn(products)
            for product_id, price in shop_results.items():
                if product_id not in prices:
                    prices[product_id] = {}
                if price is not None and price > 0:
                    prices[product_id][shop_id] = price
            log.info(f"  → 合計 {len(shop_results)} 件")
        except Exception as e:
            log.error(f"  {shop_name}: エラー - {e}", exc_info=True)
        time.sleep(2)

    # 更新日時 (JST)
    prices["_updated"] = datetime.now(JST).strftime("%Y/%m/%d %H:%M")

    DATA_DIR.mkdir(exist_ok=True)
    with open(PRICES_FILE, "w", encoding="utf-8") as f:
        json.dump(prices, f, ensure_ascii=False, indent=2)
    log.info(f"✓ prices.json 保存完了: {PRICES_FILE}")


if __name__ == "__main__":
    main()
