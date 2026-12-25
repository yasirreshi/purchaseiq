// The agent's eyes and hands. Python decides what to look at; this file opens the page, reads it with
// page.js, and closes it again. It never clicks, types or buys anything.
import { getTracked, track } from './track.js';

const PATIENCE = 18_000; // longest wait for one page, in ms

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const READY = { readProduct: (page) => page.price !== null, readResults: (page) => page.results.length > 0 };

/** What Python can ask for (purchaseiq/browser.py). `ownTab` is the tab the user is looking at. */
export const ACTIONS = {
  read_page: ({ url, what, path }, { signal }) => readInBackground(url, what === 'results' ? 'readResults' : 'readProduct', [path], signal),
  read_own_tab: (_, { ownTab }) => readTab(ownTab, 'readProduct'),
  async reload_own_tab(_, { ownTab, signal }) {
    await chrome.tabs.reload(ownTab);
    await sleep(1000); // let the old page go away
    return readWhenReady(ownTab, 'readProduct', [], signal);
  },
  photo: ({ url }) => loadPhoto(url),
  track: ({ listing, target }) => track(listing, target),
  tracked: () => getTracked(),
};

/** Read a page in a new background tab. The tab is always closed afterwards. */
export async function readInBackground(url, fn, args, signal) {
  let tab;
  try {
    signal?.throwIfAborted();
    tab = await chrome.tabs.create({ url, active: false });
    return await readWhenReady(tab.id, fn, args, signal);
  } finally {
    if (tab) chrome.tabs.remove(tab.id).catch(() => {}); // the user may have closed it
  }
}

/** Run a page.js function in a tab, putting page.js there first. */
async function readTab(tabId, fn, ...args) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ['page.js'] });
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId },
    func: (name, params) => globalThis.purchaseIQ[name](...params),
    args: [fn, args],
  });
  return result;
}

/**
 * Stores draw parts of a page after it loads, so read again until it is ready and has stopped changing.
 * If nothing useful has come after half the time, load the page once more: stores sometimes answer with an error page.
 */
async function readWhenReady(tabId, fn, args, signal) {
  const deadline = Date.now() + PATIENCE;
  const content = (page) => JSON.stringify(page, (key, value) => (['read_at', 'timer'].includes(key) ? undefined : value));
  let last = null, retried = false;
  while (Date.now() < deadline) {
    signal?.throwIfAborted();
    const page = await Promise.race([readTab(tabId, fn, ...args.filter((a) => a !== undefined)).catch(() => null), sleep(6000)]); // null while loading
    if (page?.blocked || (page && READY[fn](page) && last && content(page) === content(last))) return page;
    last = page ?? last;
    if (!retried && !(last && READY[fn](last)) && Date.now() > deadline - PATIENCE / 2) {
      retried = true;
      await chrome.tabs.reload(tabId).catch(() => {});
    }
    await sleep(800);
  }
  return last;
}

/** A small copy of a photo as raw colours, or null if this shop's picture server is not in the manifest. */
async function loadPhoto(url) {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(8000) });
    const full = await createImageBitmap(await res.blob());
    const height = 160, width = Math.max(1, Math.round((full.width * height) / full.height));
    const ctx = new OffscreenCanvas(width, height).getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, width, height);
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(full, 0, 0, width, height);
    return { width, height, rgba: await base64(ctx.getImageData(0, 0, width, height).data) };
  } catch {
    return null;
  }
}

function base64(bytes) {
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.readAsDataURL(new Blob([bytes]));
  });
}
