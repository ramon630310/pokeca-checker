// ── 定数 ──────────────────────────────────────────────
const SHOPS = [
  { id: 'morimori', name: '森森' },
  { id: 'homura',   name: 'ホムラ' },
  { id: 'icchome',  name: '一丁目' },
  { id: 'shoten',   name: '商店' },
  { id: 'rudeya',   name: 'ルデヤ' },
  { id: 'kaikyo',   name: '海峡' },
  { id: 'sommelier', name: 'ソムリエ' },
  { id: 'lantoo',   name: 'ラントゥ' },
];

const SERIES_LABEL = { S: '剣盾(S)', SV: 'SV', SPECIAL: 'スペシャル' };

// ── 状態 ──────────────────────────────────────────────
let allProducts = [];
let priceData = {};   // { productId: { shopId: price } }
let state = {
  series: 'all',
  shops: new Set(SHOPS.map(s => s.id)),
  sortByBest: true,
  query: '',
};

// ── 初期化 ────────────────────────────────────────────
async function init() {
  buildShopFilters();
  await loadData();
  render();
}

function buildShopFilters() {
  const container = document.getElementById('shop-filters');
  // 全店舗ボタン
  const allBtn = document.createElement('button');
  allBtn.className = 'filter-btn active';
  allBtn.dataset.shop = 'all';
  allBtn.textContent = '全店舗';
  allBtn.addEventListener('click', () => {
    if (state.shops.size === SHOPS.length) {
      state.shops.clear();
      allBtn.classList.remove('active');
    } else {
      SHOPS.forEach(s => state.shops.add(s.id));
      allBtn.classList.add('active');
    }
    container.querySelectorAll('[data-shop]:not([data-shop="all"])').forEach(b => {
      b.classList.toggle('active', state.shops.has(b.dataset.shop));
    });
    render();
  });
  container.appendChild(allBtn);

  SHOPS.forEach(shop => {
    const btn = document.createElement('button');
    btn.className = 'filter-btn active';
    btn.dataset.shop = shop.id;
    btn.textContent = shop.name;
    btn.addEventListener('click', () => {
      if (state.shops.has(shop.id)) {
        state.shops.delete(shop.id);
        btn.classList.remove('active');
      } else {
        state.shops.add(shop.id);
        btn.classList.add('active');
      }
      const allBtn = container.querySelector('[data-shop="all"]');
      allBtn.classList.toggle('active', state.shops.size === SHOPS.length);
      render();
    });
    container.appendChild(btn);
  });
}

async function loadData() {
  try {
    const [productsRes, pricesRes] = await Promise.all([
      fetch('data/products.json'),
      fetch('data/prices.json'),
    ]);
    allProducts = await productsRes.json();
    priceData = await pricesRes.json();
    const updated = priceData._updated || null;
    document.getElementById('last-updated').textContent = updated || '未取得';
  } catch (e) {
    // prices.json がまだない場合はスキップ
    try {
      const res = await fetch('data/products.json');
      allProducts = await res.json();
    } catch (e2) {
      console.error('products.json の読み込みに失敗', e2);
    }
    document.getElementById('last-updated').textContent = '価格データ未取得';
  }
}

// ── フィルタ・ソート ──────────────────────────────────
function getFiltered() {
  let list = allProducts.filter(p => {
    if (state.series !== 'all' && p.series !== state.series) return false;
    if (state.query) {
      const q = state.query.toLowerCase();
      if (!p.name.toLowerCase().includes(q) && !p.id.toLowerCase().includes(q)) return false;
    }
    return true;
  });

  if (state.sortByBest) {
    list = list.sort((a, b) => getBestPrice(b) - getBestPrice(a));
  } else {
    list = list.sort((a, b) => a.release.localeCompare(b.release));
  }
  return list;
}

function getBestPrice(product) {
  const prices = priceData[product.id] || {};
  const vals = SHOPS.filter(s => state.shops.has(s.id))
    .map(s => prices[s.id])
    .filter(v => v && v > 0);
  return vals.length ? Math.max(...vals) : 0;
}

function getBestShop(product) {
  const prices = priceData[product.id] || {};
  let best = null, bestVal = 0;
  SHOPS.filter(s => state.shops.has(s.id)).forEach(s => {
    const v = prices[s.id] || 0;
    if (v > bestVal) { bestVal = v; best = s.name; }
  });
  return { shop: best, price: bestVal };
}

// ── レンダリング ──────────────────────────────────────
function render() {
  renderTableHeader();
  renderTableBody();
}

function renderTableHeader() {
  const headerRow = document.getElementById('table-header');
  // 固定列はHTMLに記述済み。ショップ列を動的追加
  // 既存のショップ列を削除
  headerRow.querySelectorAll('.col-shop').forEach(el => el.remove());
  SHOPS.filter(s => state.shops.has(s.id)).forEach(shop => {
    const th = document.createElement('th');
    th.className = 'col-shop';
    th.textContent = shop.name;
    headerRow.appendChild(th);
  });
}

function renderTableBody() {
  const tbody = document.getElementById('table-body');
  const filtered = getFiltered();
  document.getElementById('item-count').textContent = `${filtered.length}件`;

  if (filtered.length === 0) {
    tbody.innerHTML = '<tr><td colspan="20" class="loading">該当商品がありません</td></tr>';
    return;
  }

  const activeShops = SHOPS.filter(s => state.shops.has(s.id));
  const rows = filtered.map(product => {
    const prices = priceData[product.id] || {};
    const { shop: bestShop, price: bestPrice } = getBestShop(product);
    const diff = bestPrice - product.retail;
    const diffText = diff > 0 ? `+¥${diff.toLocaleString()}` : diff < 0 ? `-¥${Math.abs(diff).toLocaleString()}` : '±0';
    const diffClass = diff > 0 ? 'diff-positive' : diff < 0 ? 'diff-negative' : '';

    const shopCells = activeShops.map(shop => {
      const price = prices[shop.id];
      if (!price) return `<td class="no-data shop-price">-</td>`;
      const isBest = price === bestPrice && bestPrice > 0;
      return `<td class="shop-price ${isBest ? 'is-best' : ''}">
        <a href="${prices[shop.id + '_url'] || '#'}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">
          ¥${price.toLocaleString()}
        </a>
      </td>`;
    }).join('');

    return `
      <tr class="series-${product.series}">
        <td class="name-cell">${product.name}</td>
        <td class="series-cell"><span class="badge badge-${product.series}">${SERIES_LABEL[product.series] || product.series}</span></td>
        <td class="release-cell">${product.release}</td>
        <td>¥${product.retail.toLocaleString()}</td>
        <td class="best-price">${bestPrice > 0 ? '¥' + bestPrice.toLocaleString() : '-'}</td>
        <td class="${diffClass}">${bestPrice > 0 ? diffText : '-'}</td>
        ${shopCells}
      </tr>`;
  });

  tbody.innerHTML = rows.join('');
}

// ── イベント ──────────────────────────────────────────
document.querySelectorAll('[data-series]').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-series]').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    state.series = btn.dataset.series;
    render();
  });
});

document.getElementById('sort-btn').addEventListener('click', function () {
  state.sortByBest = !state.sortByBest;
  this.classList.toggle('active', state.sortByBest);
  this.textContent = state.sortByBest ? '最高買取順 ↓' : '発売日順 ↓';
  render();
});

document.getElementById('search-input').addEventListener('input', function () {
  state.query = this.value.trim();
  render();
});

// ── 起動 ──────────────────────────────────────────────
init();
