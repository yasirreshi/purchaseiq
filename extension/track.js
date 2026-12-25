// Price tracking. Everything stays in this browser: a timer in background.js reads each tracked page
// again, adds the price to its history, and shows an alert when it is low enough.
// This part works without the Python server, so that an alert also comes when the server is not running.
import { readInBackground } from './browser.js';

const EVERY = 6 * 60; // minutes between checks, while Chrome is open
const KEEP = 200; // readings per product

export const rupees = (n) => `₹${n.toLocaleString('en-IN')}`;
export const getTracked = async () => (await chrome.storage.local.get({ tracked: {} })).tracked;
const save = (tracked) => chrome.storage.local.set({ tracked });

/** Start tracking a listing. Tracking it again only changes the target. */
export async function track({ url, title, store, price }, target) {
  const tracked = await getTracked();
  const history = tracked[url]?.history ?? [];
  tracked[url] = { url, title: title.slice(0, 90), store, target, history: [...history, { at: Date.now(), price }].slice(-KEEP) };
  await save(tracked);
  await startTimer();
  return tracked[url];
}

export async function untrack(url) {
  const { [url]: _, ...rest } = await getTracked();
  await save(rest);
}

export async function startTimer() {
  if (Object.keys(await getTracked()).length && !(await chrome.alarms.get('prices'))) await chrome.alarms.create('prices', { periodInMinutes: EVERY });
}

/** Read every tracked page once. Returns the products that are now at or below their target. */
export async function checkTracked(read = readPrice) {
  const low = [];
  for (const { url } of Object.values(await getTracked())) {
    const price = await read(url).catch(() => null);
    const tracked = await getTracked(); // again: the user may have changed the list meanwhile
    const item = tracked[url];
    if (!item) continue;
    item.failed = price === null; // shown in the panel; the last known price stays
    if (price !== null) {
      item.history = [...item.history, { at: Date.now(), price }].slice(-KEEP);
      if (price <= item.target) low.push(item);
      if (price <= item.target && !(price >= item.alerted)) {
        item.alerted = price; // one alert per price, not one every six hours
        await alertUser(item, price);
      }
      if (price > item.target) delete item.alerted;
    }
    await save(tracked);
  }
  return low;
}

async function readPrice(url) {
  const page = await readInBackground(url, 'readProduct', []);
  return page?.blocked ? null : page?.price ?? null;
}

async function alertUser({ url, title, store, target }, price) {
  await chrome.action.setBadgeText({ text: '!' });
  await chrome.notifications.create(url, {
    type: 'basic',
    iconUrl: chrome.runtime.getURL('icons/128.png'),
    title: `${rupees(price)} at ${store}`,
    message: `${title} is at or below your target of ${rupees(target)}.`,
  });
}
