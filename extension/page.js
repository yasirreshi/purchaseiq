// Runs inside a store's page. It only reads: it never clicks, types or changes anything.
//   readProduct()        everything visible about the product on this page
//   readResults(path)    the products listed on a search page
// The price is what the page shows: the rupee amount in the largest type. Ratings and returns come
// first from the structured data the store publishes (JSON-LD), then from Amazon's element ids or the visible text.
(() => {
  if (globalThis.purchaseIQ) return; // already in this page

  const clean = (s) => (s ?? '').replace(/[\u200e\u200f]/g, '').replace(/\s+/g, ' ').trim();
  const number = (s) => Number(String(s).replace(/[^\d.]/g, '')) || null;
  const $ = (selector) => document.querySelector(selector);
  const BLOCKED = /access denied|enter the characters you see|unusual traffic|are you a human|not a robot/i;
  // Rupee amounts that are not the selling price.
  const NOT_PRICE = /m\.?r\.?p|emi|month|\/mo|\bx \d+ ?m|off\b|save|saving|cashback|exchange|up ?to|protect|warranty|discount|min(imum)? purchase/i;

  /** Is this inside a link to another page? On a product page that is an advert or another product. */
  function linksAway(el) {
    const link = el.closest('a[href]');
    if (!link || !/^http/.test(link.href)) return false;
    const { origin, pathname } = new URL(link.href);
    return origin + pathname !== location.origin + location.pathname;
  }

  /** Every visible rupee amount under `root`, with its font size and whether it is an old price. */
  function amounts(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const found = [];
    let sign = ''; // some stores put "₹" or "Rs." and the number in separate parts
    while (walker.nextNode()) {
      const text = sign + walker.currentNode.data;
      if (!text.trim()) continue;
      sign = /^(₹|Rs\.?)$/.test(text.trim()) ? '₹' : '';
      const match = /(?:₹|Rs\.?)\s*(\d[\d,]*(?:\.\d+)?)/.exec(text);
      const el = walker.currentNode.parentElement;
      if (!match || !el.checkVisibility()) continue;
      const struck = [el, el.parentElement, el.parentElement.parentElement].some((x) => x && getComputedStyle(x).textDecorationLine.includes('line-through'));
      found.push({
        value: Math.round(number(match[1])),
        size: parseFloat(getComputedStyle(el).fontSize),
        old: struck || /m\.?r\.?p/i.test(text), // or labelled as MRP
        isPrice: !struck && !NOT_PRICE.test(text),
        top: el.getBoundingClientRect().top + scrollY,
        el,
      });
    }
    return found;
  }

  /** The selling price is the rupee amount in the largest type; the MRP is a higher amount next to it that is crossed out or labelled. */
  function priceAndMrp(root, maxTop = Infinity, skip = () => false) {
    const found = amounts(root).filter((a) => a.top < maxTop);
    const own = found.filter((a) => !skip(a.el));
    const all = own.some((a) => a.isPrice) ? own : found;
    const shown = all.filter((a) => a.isPrice).reduce((best, a) => (a.size > (best?.size ?? 0) ? a : best), null);
    if (!shown) return { price: null, mrp: null };
    const price = shown.value;
    const adverts = new Set(found.filter((a) => !all.includes(a)).map((a) => a.el.closest('a').innerText));
    const text = [...adverts].reduce((rest, advert) => rest.replace(advert, ' '), root.innerText);
    const at = text.indexOf(price.toLocaleString('en-IN'));
    const nearby = text.slice(Math.max(0, at - 150), at + 300); // further away is the MRP of another product
    const distance = (a) => Math.abs(a.top - shown.top);
    const crossedOut = all.filter((a) => a.old && a.value > price && distance(a) < 200).sort((a, b) => distance(a) - distance(b))[0]?.value;
    // Flipkart: "64% 7,999 ₹2,800"
    const beforePrice = number(new RegExp(`%\\s*(\\d[\\d,]{2,})\\s*₹\\s*${price.toLocaleString('en-IN')}\\b`).exec(text)?.[1] ?? '');
    const labelled = number(/M\.?R\.?P\.?:?\s*(?:₹|Rs\.?)\s*([\d,]+)/i.exec(nearby)?.[1] ?? '');
    return { price, mrp: [crossedOut, beforePrice, labelled].find((v) => v > price) ?? null };
  }

  function structuredProduct() {
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        const data = JSON.parse(script.textContent);
        const items = [data, data['@graph']].flat(2).filter(Boolean);
        const product = items.find((x) => x['@type'] === 'Product' || (x.offers && x.name));
        if (product) return product;
      } catch {
        // Broken JSON-LD on the page: use the visible text instead.
      }
    }
    return {};
  }

  function readProduct() {
    // Flipkart has two layouts. The second one breaks "7-Day Return" and "Delivery by 25 Dec" into two lines.
    const body = document.body.innerText.replace(/(\d-days?|\bdelivery(?: by)?)\s*\n\s*(return|replacement|by \d|\w+day,)/gi, '$1 $2');
    const lines = body.split('\n').map(clean).filter(Boolean);
    const line = (pattern, maxLength = 160) => lines.find((l) => l.length <= maxLength && pattern.test(l)) ?? null;
    const data = structuredProduct();
    const offer = [data.offers].flat()[0] ?? {};
    const rating = data.aggregateRating ?? {};
    const shown = priceAndMrp(document.body, 1600, linksAway); // below this are other products
    const ratingLine = /([1-5]\.\d)\s*(?:\(|based on)?\s*([\d,]+)\s*Ratings?/i.exec(body);
    const headings = [...document.querySelectorAll('h1')].map((h) => h.innerText).join(' '); // Myntra: brand and name
    const names = [$('#productTitle')?.textContent, data.name, headings, document.title].map(clean).filter(Boolean);
    const name = names.slice(0, -1).find((n) => n.length >= 12) ?? names[0]; // "Campus" alone is not a name
    const label = (pattern) => labelled(lines, pattern);
    const specs = readSpecs();
    const after = (words) => new RegExp(`(?:^|\\n)\\s*(?:${words})\\s*:?\\s*\\n?\\s*([^\\n]{2,60})`, 'i').exec(body)?.[1];
    const soldBy = $('#sellerProfileTriggerId')?.textContent ?? after('Seller|Sold by') ?? after('Fulfilled by');
    const sellerRating = /(?:Seller|Sold by|Fulfilled by)[^\n]*\n(?:[^\n]*\n){0,3}?\s*([1-5]\.\d)\s*•?\s*\n?\s*(?:•\s*)?(\d+)\s*years?/i.exec(body);

    return {
      url: location.href,
      title: name.slice(0, 200),
      site: $('meta[property="og:site_name"]')?.content ?? null,
      brand: clean(typeof data.brand === 'string' ? data.brand : data.brand?.name) || specs['Brand Name'] || specs.Brand || null,
      price: shown.price ?? number(offer.price ?? ''),
      mrp: shown.mrp,
      rating: Math.round(10 * number(rating.ratingValue ?? $('#acrPopover')?.title.split(' ')[0] ?? ratingLine?.[1] ?? '')) / 10 || null,
      rating_count: number(rating.ratingCount ?? $('#acrCustomerReviewText')?.textContent ?? ratingLine?.[2] ?? rating.reviewCount ?? ''),
      seller: clean(soldBy) || null,
      seller_rating: number(sellerRating?.[1] ?? ''),
      seller_years: number(sellerRating?.[2] ?? ''),
      returns: clean(offer.hasMerchantReturnPolicy?.description) || returnPolicy(lines),
      warranty: lines.find((l) => l.length < 90 && /\d+\s*-?\s*(year|month)s?.{0,30}warranty/i.test(l) && !/extended|₹/i.test(l)) ?? null, // not the paid extra ones
      delivery: line(/free delivery|(delivery|get it) by .*\d/i, 90),
      fees: lines.filter((l) => l.length < 60 && /₹\s*\d+.*\bfee\b|\b(fee|delivery charge)s?\b.*₹\s*\d+/i.test(l)).slice(0, 3),
      in_stock: /OutOfStock/i.test(offer.availability) || /unavailable|out of stock/i.test($('#availability')?.textContent) ? false : offer.availability || $('#availability') ? true : null,
      stock_note: line(/only (a )?(few|\d+) left|few left|selling fast/i, 80),
      offers: readOffers(lines),
      // To recognise the same article in another shop
      style_code: styleCode(label('style ?code|item model number|model number')),
      colour: label('(?:select(?:ed)? )?colou?r(?: name)?') ?? (clean(data.color) || inScripts('baseColour')),
      fabric: /\d{1,3}\s?%\s?[a-z ]{0,20}(cotton|polyester|viscose|rayon|modal|linen|nylon|wool|elastane)[^\n]{0,60}/i.exec(body)?.[0] ?? label('fabric(?: type| composition)?|material(?: composition)?'),
      fit: /^.{3,30}$/.exec(label('fit(?: type)?') ?? '')?.[0] ?? null,
      pack: number(/^\d+/.exec(label('pack of|net quantity') ?? '')?.[0] ?? ''),
      photo: mainPhoto(data),
      sizes: readSizes(),
      specs,
      timer: readTimer(lines),
      reviews: readReviews(data),
      blocked: BLOCKED.test(body.slice(0, 2000)) && lines.length < 60,
      read_at: Date.now(),
    };
  }

  /** "7-Day Return", "10 days Service Centre Replacement", "Product Non-Returnable". Not the terms of an optional coupon. */
  function returnPolicy(lines) {
    const policy = /non-?returnable|\d+[\s-]*days?.{0,25}(replacement|return|refund)|(replacement|return|refund).{0,25}\d+[\s-]*days?/i;
    return lines.find((l) => l.length <= 160 && policy.test(l) && !/coupon|use code/i.test(l))?.replace(/\W+(know more)?$/i, '') ?? null;
  }

  /** The product's main photo: named by the page, or else the largest picture near the top. */
  function mainPhoto(data) {
    const image = [data.image].flat()[0];
    const named = [$('#landingImage')?.src, $('meta[property="og:image"]')?.content, image?.url ?? image].find((u) => /^https?:/.test(u) && !/icon|logo/i.test(u));
    if (named) return named;
    const area = (i) => i.clientWidth * i.clientHeight;
    const large = [...document.images].filter((i) => /^https?:/.test(i.currentSrc || i.src) && i.getBoundingClientRect().top + scrollY < 900 && area(i) > 40_000).sort((a, b) => area(b) - area(a))[0];
    return large ? large.currentSrc || large.src : null;
  }

  /** The value next to or below a label, e.g. "Style Code" and then "JE9348". */
  function labelled(lines, pattern) {
    const re = new RegExp(`^(?:${pattern})\\s*(?::\\s*(.*))?$`, 'i');
    for (let i = 0; i < lines.length; i++) {
      const found = lines[i].length < 120 && re.exec(lines[i]);
      const value = found && (found[1] || lines[i + 1]);
      if (value && value.length <= 100 && !/^(style|size|select|fabric|pattern|comfort|quality|design|more|₹)\b/i.test(value)) return value;
    }
    return null;
  }

  /** Only what looks like a maker's code. (The "mpn" in a shop's structured data is often the shop's own number.) */
  const styleCode = (value) => (/^(?=.*\d)[a-z0-9][\w./ -]{3,29}$/i.test(value ?? '') ? value : null);

  /** A text value from the data some shops put into the page's scripts. */
  function inScripts(keys) {
    for (const script of document.scripts) {
      const found = new RegExp(`"(?:${keys})"\\s*:\\s*"([^"]{2,40})"`).exec(script.textContent);
      if (found) return found[1];
    }
    return null;
  }

  /** The sizes offered below "Select size", with their own price if they have one: [{ size, in_stock, price }]. */
  function readSizes() {
    const SIZE = /^(?:XXS|XS|S|M|L|XL|XXL|XXXL|[2-6]XL|(?:UK|IND?)?[ -]?(?:[5-9]|[1-5]\d)(?:\.5)?|Free Size|One ?size)$/i;
    const own = (el) => clean([...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join(''));
    const elements = [...document.body.querySelectorAll('button, li, a, p, span, div, h2, h3, h4, label')];
    const heading = elements.find((el) => /^(select (a )?size|sizes?\b\s*:?)/i.test(own(el)) && el.checkVisibility());
    if (!heading) return null;
    const top = heading.getBoundingClientRect().top;
    const found = new Map();
    let last = 60; // the sizes are one block: a number further down is something else
    for (const el of elements) {
      const size = own(el);
      if (!SIZE.test(size) || found.has(size)) continue;
      const y = el.getBoundingClientRect().top - top;
      if (y < -5 || y > last + 90 || !el.checkVisibility()) continue;
      last = Math.max(last, y);
      const box = el.closest('button, li, a') ?? el.parentElement;
      const around = [el, el.parentElement, box, box.parentElement];
      const text = clean((box.parentElement.innerText.length < 60 ? box.parentElement : box).innerText);
      const off = around.some((x) => x.disabled || (x.tagName === 'A' && !x.hasAttribute('href')) || // a size without a link: Flipkart's sold-out ones
        x.getAttribute('aria-disabled') === 'true' || /disabled|unavailable|sold-?out|out-?of-?stock/i.test(x.className)) || /sold out|out of stock/i.test(text) || getComputedStyle(el).textDecorationLine.includes('line-through');
      found.set(size, { size, in_stock: !off, price: number(/(?:₹|Rs\.?)\s*([\d,]+)/.exec(text)?.[1] ?? '') ?? undefined });
    }
    return found.size ? [...found.values()] : null;
  }

  /** The shop's specification rows: { "Battery life": "30 Hours", … }. The shop states them; nobody tested them. */
  function readSpecs() {
    const specs = {};
    const SKIP = /asin|rank|review|rating|import|packer|manufactur|\bdate|generic|customer|seller|deliver|login|cart|address|country|price|offer|\bemi\b|exchange|upc|item part|department|caption|audio track|categor|question|select|available at|protection|chapters|cancel|highlight|current time|duration|remaining|playback|stream/i;
    const isRow = (el) => el.children.length === 2 && el.textContent.length <= 220;
    for (const row of document.querySelectorAll('tr, li, div')) {
      // A table row, or one of at least three rows of the same shape
      if (!isRow(row) || (row.tagName !== 'TR' && [...row.parentElement.children].filter(isRow).length < 3)) continue;
      const [name, value] = [...row.children].map((c) => clean(c.innerText).replace(/\s*:$/, ''));
      if (!name || !value || name.length > 40 || value.length > 90 || !/^[A-Z]/i.test(name) || /₹|\boff\b/i.test(name + value) || SKIP.test(name) || /^\W*$/.test(value)) continue;
      specs[name] ??= value;
      if (Object.keys(specs).length >= 45) break;
    }
    return specs;
  }

  /** Bank, card, coupon and EMI offers, as the page words them. */
  function readOffers(lines) {
    const offers = new Set();
    lines.forEach((l, i) => {
      if (l.length > 200 || /^₹[\d,]+ with /i.test(l)) return; // "₹37,749 with …" belongs to another product
      if (/^₹[\d,]+ off$/i.test(l)) offers.add(clean([l, ...lines.slice(i + 1, i + 3).filter((x) => /card|bank|cashback|upi|emi/i.test(x))].join(' ')));
      else if (/\d/.test(l) && /instant discount|cashback|coupon|discount on .*card|no cost emi|\/mo(nth)?\b|₹[\d,]+ x \d+ ?m|get this for only|use code/i.test(l)) offers.add(l);
    });
    return [...offers].slice(0, 8);
  }

  /** A countdown near words such as "ends in", as seconds left. Not the one for the delivery: "Order in 01h 59m". */
  function readTimer(lines) {
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].length > 80 || !/ends|expires|hurry|deal|offer|left/i.test(lines[i])) continue;
      const near = lines.slice(i, i + 7).join(' ').slice(0, 160);
      const clock = /\b(?:(\d{1,2})\s*:\s*)?(\d{1,2})\s*:\s*(\d{2})\b(?!\s*[ap]m)/i.exec(near) ?? /\b(?:(\d{1,2})\s*h\w*\s*:?\s*)?(\d{1,2})\s*m\w*\s*:?\s*(\d{1,2})\s*s/i.exec(near);
      const before = clock && near.slice(0, clock.index);
      if (clock && !/deliver|dispatch|shipping|order (with)?in\b|get it/i.test(before)) return { text: near.slice(0, clock.index + clock[0].length).replace(/^.+(?=\s.{25,40}$)/, '…'), seconds_left: Number(clock[1] ?? 0) * 3600 + Number(clock[2]) * 60 + Number(clock[3]) };
    }
    return null;
  }

  function readReviews(data) {
    const fromData = [data.review ?? []].flat().map((r) => ({
      stars: Number(r.reviewRating?.ratingValue) || null,
      date: r.datePublished ?? null,
      verified: null, // not stated
      text: clean(r.reviewBody).slice(0, 350),
    }));
    const fromAmazon = [...document.querySelectorAll('[data-hook="review"]')].map((r) => {
      const part = (hook) => clean(r.querySelector(`[data-hook="${hook}"]`)?.textContent);
      return {
        stars: number(part('review-star-rating').split(' ')[0]),
        date: part('review-date').replace(/^.* on /, '') || null,
        verified: !!r.querySelector('[data-hook="avp-badge"]'),
        text: `${part('reviewTitle')}. ${part('reviewText') || part('review-body')}`.replace(/(Brief|Full) content visible, double tap to read (full|brief) content\.|Read (more|less)/g, '').slice(0, 350),
      };
    });
    return [...fromData, ...fromAmazon].filter((r) => r.text.length > 3).slice(0, 15);
  }

  /** Search results: for each product link, the largest box that holds only that product is its card. */
  function readResults(path) {
    const productOf = (a) => {
      const url = new URL(a.href);
      if (url.origin !== location.origin || !url.pathname.includes(path)) return null;
      const amazon = /\/dp\/(\w{10})/.exec(url.pathname);
      const pid = url.searchParams.get('pid'); // Flipkart: which colour or size
      return url.origin + (amazon ? `/dp/${amazon[1]}` : url.pathname + (pid ? `?pid=${pid}` : ''));
    };
    const results = new Map();
    for (const link of document.querySelectorAll('a[href]')) {
      const url = productOf(link);
      if (!url || results.has(url)) continue;
      let card = link.closest('[data-component-type="s-search-result"]');
      if (!card) {
        const onlyThis = (box) => [...box.querySelectorAll('a[href]')].every((a) => [null, url].includes(productOf(a)));
        card = link;
        while (card.parentElement !== document.body && onlyThis(card.parentElement)) card = card.parentElement;
      }
      const text = clean(card.innerText);
      const { price, mrp } = priceAndMrp(card);
      if (!price || text.length > 1500) continue; // a menu link or an advert, not a result
      // The first of these that looks like a full product name: heading, picture text, link title, longest line of the link.
      const names = [
        [...card.querySelectorAll('h2')].map((h) => h.innerText).join(' '),
        ...[...card.querySelectorAll('img[alt]')].map((i) => i.alt),
        ...[...card.querySelectorAll('a[title]')].map((a) => a.title),
        ...link.innerText.split('\n').filter((l) => !l.includes('₹')).sort((a, b) => b.length - a.length),
      ].map(clean);
      const name = names.find((n) => n.length >= 15) ?? names[0];
      // Flipkart shows the brand of clothes on its own line above the name.
      const above = location.hostname.endsWith('flipkart.com') ? /([^\n]{2,30})\n+$/.exec(card.innerText.split(name)[0])?.[1] ?? '' : '';
      const brand = /₹|%|\d{2}|^ad$|sponsored|seller|compare|choice|new arrival|unavailable/i.test(above) || name.toLowerCase().includes(above.toLowerCase()) ? '' : `${above} `;
      const rating = /([1-4]\.\d|5\.0)\s*(?:out of 5|\()/.exec(text); // not "Bluetooth 5.4"
      const count = /\(([\d,.]+)(K?)\)/i.exec(text);
      const joined = /([1-5]\.\d)\s*([\d,]+)()\s*Ratings/.exec(text) ?? /^([1-5](?:\.\d)?) \| ([\d.]+)(k?)/i.exec(text); // Flipkart: "4.2" and "26,970 Ratings"; Myntra: "4.4 | 1.2k"
      results.set(url, {
        url,
        title: (brand + name).replace(/(-[^-]+){2}-TATA CLIQ$/i, '').slice(0, 160),
        price,
        mrp,
        rating: Number(joined?.[1] ?? rating?.[1]) || null,
        rating_count: joined ? Math.round(number(joined[2]) * (joined[3] ? 1000 : 1)) : count ? Math.round(number(count[1]) * (count[2] ? 1000 : 1)) : null,
        photo: [...card.querySelectorAll('img')].map((i) => i.currentSrc || i.src).find((u) => /^https?:/.test(u) && !/\.svg|icon|logo/i.test(u)) ?? null,
      });
    }
    return { results: [...results.values()].slice(0, 24), blocked: BLOCKED.test(document.body.innerText.slice(0, 2000)) && results.size === 0 };
  }

  globalThis.purchaseIQ = { readProduct, readResults };
})();
