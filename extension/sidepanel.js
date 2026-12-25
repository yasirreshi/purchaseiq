// The side panel. It sends the question to the Python server, does what the agent asks for in the
// browser (browser.js), and draws each step as it arrives. It takes no decisions itself.
import { ACTIONS } from './browser.js';
import { checkTracked, getTracked, rupees, track, untrack } from './track.js';

const $ = (id) => document.getElementById(id);
const options = new URLSearchParams(location.search); // ?tabId=…&port=… are for the automated browser tests
const SERVER = `ws://127.0.0.1:${options.get('port') ?? 8765}/agent`; // the port is also in run.py
const OFFLINE = 'The Python server is not running. Start it with start.bat (Windows) or ./start.sh, and this panel connects by itself.';

let socket; // one connection is one chat
let running = null; // AbortController while the agent works
let ownTab = null; // the tab the panel sits next to
let listings = {}; // for the links and photos on the card

// ---------- The connection to Python ----------

function connect() {
  const mine = (socket = new WebSocket(SERVER));
  mine.onmessage = ({ data }) => mine === socket && receive(JSON.parse(data));
  mine.onclose = () => {
    if (mine !== socket) return; // "New chat" replaced it
    if (running) {
      draw({ type: 'error', text: 'The connection to the Python server was lost.' });
      done();
    }
    $('send').disabled = true;
    setStatus(OFFLINE, true);
    setTimeout(connect, 2000);
  };
}

function send(message) {
  if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

async function receive(message) {
  switch (message.type) {
    case 'hello':
      $('send').disabled = !message.ready;
      $('server').textContent = message.ready ? `Connected to the Python server. Model: ${message.model}.` : 'Connected to the Python server, but it has no Gemini key.';
      return setStatus(message.ready ? '' : 'Put your Gemini key in the .env file and restart the Python server.', !message.ready);
    case 'browser':
      return send({ type: 'browser_result', id: message.id, ...(await act(message)) });
    case 'card':
      ({ listings } = message);
      return showDecision(message.decision);
    case 'wait':
      return setStatus(`Gemini is busy or rate-limited. Trying again after ${message.seconds} s.`);
    case 'done':
      return done();
    case 'log':
      await navigator.clipboard.writeText(message.text);
      return setStatus('Log copied.');
    default:
      return draw(message);
  }
}

/** Do one thing in the browser for the agent. An error goes back as text, so the agent can react to it. */
async function act({ action, ...details }) {
  try {
    return { ok: true, value: await ACTIONS[action](details, { ownTab, signal: running?.signal }) };
  } catch (e) {
    return { ok: false, error: e.message };
  }
}

// ---------- Settings ----------

const SIZES = ['tops', 'bottoms', 'shoes'];
const { prefs } = await chrome.storage.local.get({ prefs: {} });
for (const name of ['budget', 'brands', 'cards']) $(name).value = prefs[name] ?? '';
$('priority').value = prefs.priority ?? 'balanced';
for (const kind of SIZES) $(`size-${kind}`).value = prefs.sizes?.[kind] ?? '';
$('settings').addEventListener('change', () => chrome.storage.local.set({ prefs: preferences() }));

const preferences = () => ({
  budget: Number($('budget').value) || null,
  priority: $('priority').value,
  brands: $('brands').value.trim(),
  cards: $('cards').value.trim(),
  sizes: Object.fromEntries(SIZES.map((kind) => [kind, $(`size-${kind}`).value.trim()])),
});

// ---------- Run ----------

$('ask').addEventListener('submit', (e) => {
  e.preventDefault();
  if (!running) return run($('question').value.trim());
  running.abort(new Error('Stopped by you.'));
  send({ type: 'stop' });
});
$('question').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!running) $('ask').requestSubmit();
  }
});
for (const button of $('examples').querySelectorAll('button')) button.addEventListener('click', () => run(button.textContent));

async function run(question) {
  if (!question || running || $('send').disabled) return;
  running = new AbortController();
  $('send').textContent = 'Stop';
  $('question').value = '';
  $('examples').hidden = true;
  ownTab = await currentTab();
  startSection($('plain').checked);
  send({ type: 'start', question, plain: $('plain').checked, prefs: preferences() });
}

function done() {
  running = null;
  $('send').textContent = 'Run';
}

async function currentTab() {
  if (options.has('tabId')) return Number(options.get('tabId'));
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab?.id;
}

// ---------- The steps ----------
// Each question gets a section: the decision and the answer on top, and below them the whole
// reasoning chain, every LLM query, tool call and result, in the order it happened.

let section; // { box, summary, heading, chain, plain, queries, tools, tokens }

function startSection(plain) {
  const [summary, heading, chain] = [el('div'), el('h2', 'Investigating…'), el('div')];
  const box = named('section', 'run', summary, heading, chain);
  $('steps').append(box);
  section = { box, summary, heading, chain, plain, queries: 0, tools: 0, tokens: 0 };
}

const count = (n, one, many) => `${n.toLocaleString('en-IN')} ${n === 1 ? one : many}`;

function draw(e) {
  $('copy').disabled = false;
  if (e.type === 'query') section.queries++;
  if (e.type === 'tool_call') section.tools++;
  if (e.type === 'response') section.tokens += (e.tokens.input ?? 0) + (e.tokens.output ?? 0);
  const ended = e.type === 'answer' || e.type === 'error';
  const work = `${count(section.queries, 'LLM query', 'LLM queries')}, ${count(section.tools, 'tool call', 'tool calls')}${section.tokens ? `, ${count(section.tokens, 'token', 'tokens')}` : ''}`;
  setStatus(`${ended ? 'Done' : 'Working'}: ${work}`);

  const step = STEPS[e.type]?.(e);
  if (!step) return;
  step.classList.add('step', e.type);
  if (section.plain) step.classList.add('plain');
  (ended || e.type === 'question' ? section.summary : section.chain).append(step);
  if (!ended) return step.scrollIntoView({ block: 'end', behavior: 'smooth' });

  section.heading.textContent = `How it got there: ${work}`;
  section.chain.append(named('div', 'step query', e.type === 'answer' ? 'Final answer: shown at the top.' : 'The run stopped here.'));
  section.box.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

const STEPS = {
  question: (e) => el('div', e.text),
  query: (e) => el('div', `Query ${e.n}: sending ${count(e.messages, 'message', 'messages')} to the LLM`),
  response({ tokens: t }) {
    const query = [...section.chain.querySelectorAll('.query')].at(-1);
    if (t.input) query.append(` · ${count(t.input, 'token', 'tokens')} in${t.cached ? ` (${t.cached.toLocaleString('en-IN')} cached)` : ''}, ${t.output.toLocaleString('en-IN')} out`);
  },
  thinking: (e) => el('details', el('summary', 'Thinking'), e.text.replaceAll('**', '')),
  reason: (e) => el('div', e.text),
  tool_call: (e) => el('div', el('b', e.name), el('code', JSON.stringify(e.args))),
  tool_result(e) {
    const box = el('div', el('pre', JSON.stringify(e.content, null, 1)));
    if (!e.ok) box.classList.add('failed');
    return box;
  },
  check: (e) => el('div', el('b', 'Answer sent back to the LLM. '), e.text),
  note: (e) => el('div', el('b', 'Note to the LLM. '), e.text),
  answer: (e) => el('div', e.text),
  error: (e) => el('div', e.text),
};

// ---------- The decision card ----------
// Everything in it was worked out by Python code from pages that were read. The LLM's own words come below it.

const COLOURS = { BUY: 'good', 'BUY ELSEWHERE': 'good', WAIT: 'caution', AVOID: 'bad' }; // INSUFFICIENT EVIDENCE stays grey
const MARKS = { good: '✓', caution: '!', bad: '✕', unknown: '?', confirmed: '✓', 'stores agree': '=', exaggerated: '!', contradicted: '✕', unverified: '?' };

function showDecision(d) {
  const here = d.open_page && !d.open_page.recommended_is;
  const card = named('div', `decision ${COLOURS[d.verdict] ?? 'unknown'}`,
    named('p', 'verdict', d.verdict),
    named('p', 'because', d.because),
    named('p', 'pick', d.verdict === 'INSUFFICIENT EVIDENCE' ? 'Best so far: ' : '', el('b', rupees(d.price)), ' ', linkTo(d.listing_id, `at ${d.store}${here ? ', on this page' : ''}`)),
    named('p', 'product', d.product),
    ...[d.price_includes && `That is ${d.price_includes}.`, d.better_product && betterProduct(d.better_product), d.colour].filter(Boolean).map((line) => el('p', line)),
    named('p', 'evidence', `Evidence: ${d.evidence}, ${d.confidence} confidence`),
    named('ul', 'chips', ...d.checks.map((c) => named('li', c.status, mark(c.status), c.check))),
    ...(d.looks_alike ? [lookalikes(d)] : []),
    more('The evidence', `${d.checks.length} checks, with their sources`, checks(d)),
    more('What you pay', '', ...payment(d)),
    ...(d.store_claims ? [more(`What ${d.claims_by} claims`, claimsInShort(d.store_claims), claims(d.store_claims))] : []),
    more('The product', d.category, ...product(d)),
    more('All offers', `${d.products.flatMap((p) => p.sellers).length} compared`, stores(d.products.find((p) => p.product === d.product)), ...(d.other_colours ? [otherColours(d)] : []), ...(d.alternatives ? [alternatives(d)] : [])),
    ...(d.firmness ? [more('How firm is it?', d.close_call ? 'close call' : 'firm', el('p', d.firmness), named('ul', 'change', ...d.what_could_change.map((line) => el('li', line))))] : []),
    actions(d),
    named('p', 'by', 'This card is worked out by code from the pages that were read, not by the AI.'),
  );
  section.summary.querySelector('.decision')?.remove();
  section.summary.querySelector('.question')?.after(card);
}

/** A part of the card that opens on a click. */
const more = (title, note, ...children) => el('details', el('summary', title, note ? el('small', ` · ${note}`) : ''), ...children);
const mark = (status) => Object.assign(named('span', 'mark', MARKS[status]), { title: status });
const linkTo = (id, text) => Object.assign(el('a', text), { href: listings[id].url, target: '_blank' });
const row = (status, title, ...text) => named('li', status, mark(status), el('span', el('b', title), ' ', ...text));

/** Where a finding was read, and when. */
function sourceOf(id) {
  const { store, read_at } = listings[id];
  return linkTo(id, `${store}${read_at ? `, ${new Date(read_at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })}` : ''}`);
}

function checks(d) {
  return el('ul', ...d.checks.map(({ check, status, finding, source, evidence: e }) =>
    row(status, check, finding, named('small', 'proof', ...(e ? [`${capital(e.basis)}, ${e.verified}, ${e.confidence} confidence${e.old ? `, ${e.old}` : ''} · `] : []), sourceOf(source)))));
}

function payment(d) {
  const { payable: p, open_page: o } = d;
  const lines = [['Price on the page', p.listed_price], ['Fees that everyone pays', p.fees], ['You pay', p.you_pay, true], [`With your card${p.at_most ? ', at best' : ''}`, p.with_your_card]].filter(([, n]) => n);
  const deal = o?.finding && el('p', 'Deal on the open page: ', named('b', ['misleading', 'overpriced'].includes(o.deal) ? 'warn' : '', o.deal), `. ${o.finding}`);
  return [
    el('table', ...lines.map(([name, n, bold]) => el('tr', el('td', bold ? el('b', name) : name), el('td', bold ? el('b', rupees(n)) : rupees(n))))),
    ...[
      o?.recommended_is && `${capital(o.recommended_is)} ${o.recommended_is === 'the same price' ? 'as' : 'than'} the page you have open (${rupees(o.price)}${o.price_includes ? ' with fees' : ''}).`,
      deal, d.offers, d.cheaper_option,
    ].filter(Boolean).map((line) => (line.nodeType ? line : el('p', line))),
    ...(p.not_counted.length ? [el('p', 'Not counted, because each has a condition:'), named('ul', 'change', ...p.not_counted.map((x) => el('li', `${x.offer} (${x.kind})`)))] : []),
  ];
}

const claims = (list) => el('ul', ...list.map((c) => row(c.status, `“${c.claim}”`, `${c.status}. ${c.how}`)));
const claimsInShort = (list) => ['contradicted', 'exaggerated', 'confirmed', 'stores agree', 'unverified'].map((s) => [list.filter((c) => c.status === s).length, s]).filter(([n]) => n).map(([n, s]) => `${n} ${s === 'stores agree' ? 'agreed by stores' : s}`).join(', ');

function product(d) {
  const themes = (verb, counts) => (Object.keys(counts).length ? ` Buyers ${verb} ${Object.entries(counts).slice(0, 5).map(([name, n]) => `${name} (${n})`).join(', ')}.` : '');
  const { buyers: b, key_facts: facts, specifications: specs } = d;
  return [
    ...(facts ? [el('table', ...facts.map((f) => el('tr', el('th', capital(f.fact)), el('td', f.value, named('small', 'proof', f.verified)))))] : []),
    b ? el('p', `${count(b.reviews_read, 'visible review', 'visible reviews')}.${themes('praise', b.praised)}${themes('criticise', b.criticised)} ${b.failures ? count(b.failures, 'review reports', 'reviews report') : 'No review reports'} a failure.`) : el('p', 'No reviews were read.'),
    ...(specs?.length ? [el('p', 'Compared with the other products, as the stores state it:'), specifications(specs)] : []),
    el('p', 'Nothing here was tested by PurchaseIQ: facts are stated by the stores, opinions by buyers.'),
  ];
}

const betterProduct = (b) => el('span', 'Another product scores higher: ', linkTo(b.listing_id, b.product), ` at ${rupees(b.price)} (${b.why}).`);

/** Offers that look the same but could not be proven: the user sees both photos and decides. */
function lookalikes(d) {
  const photo = (id) => Object.assign(el('img'), { src: listings[id].photo ?? '', alt: '' });
  const first = listings[d.listing_id].first_seen;
  return el('div', named('p', 'evidence', 'Looks alike, but not proven to be the same'), ...d.looks_alike.map((o) =>
    named('div', 'alike', photo(first), photo(o.listing_id), el('div',
      linkTo(o.listing_id, `${o.store} ${rupees(o.price)}`), el('div', `Not proven: ${o.not_proven}.`),
      button('It is the same item', () => {
        send({ type: 'confirm_same', listing_id: o.listing_id });
        run(`I compared the photos: ${o.listing_id} at ${o.store} is the same item. Update the decision.`);
      })))));
}

/** Specifications side by side, as the stores state them. */
function specifications(rows) {
  const names = Object.keys(rows[0]).slice(1);
  return el('table', el('tr', ...['', ...names].map((h) => el('th', h))), ...rows.map(({ specification, ...values }) => el('tr', el('th', capital(specification)), ...names.map((n) => el('td', values[n])))));
}

function stores({ sellers }) {
  const table = el('table', el('tr', ...['Store', 'You pay', 'Score', 'Seller'].map((h) => el('th', h))));
  for (const s of sellers) {
    table.append(el('tr', el('td', linkTo(s.listing_id, s.store)), el('td', rupees(s.price), s.price_on_page ? el('small', ' with fees') : ''), el('td', `${s.seller_score}`), el('td', s.seller_checked ? 'checked' : 'not checked')));
    if (s.concerns.length) table.append(el('tr', Object.assign(named('td', 'concerns', s.concerns.join(' ')), { colSpan: 4 })));
  }
  return table;
}

const otherColours = (d) => el('p', 'The same style in other colours: ', ...d.other_colours.flatMap((o, i) => [i ? ', ' : '', linkTo(o.listing_id, `${o.colour} at ${o.store}`), ` ${rupees(o.price)}`]), '.');

const alternatives = (d) => el('table', el('tr', ...['Alternatives', 'Price', 'Rating', 'Score'].map((h) => el('th', h))), ...d.alternatives.map((a) =>
  el('tr', el('td', linkTo(a.listing_id, a.product)), el('td', rupees(a.price)), el('td', a.rating ? `★ ${a.rating}` : 'no rating'), el('td', `${a.product_score}`))));

function actions(d) {
  const buttons = named('div', 'row');
  const listing = listings[d.listing_id];
  if (!d.alternatives) buttons.append(button('Compare alternatives', () => run(`Compare the ${d.product} with the two best alternatives.`)));
  if (listing.can_track) {
    buttons.append(button('Track this price', async (e) => {
      const { target } = await track(listing, listing.price - 1);
      e.target.textContent = `Tracking: alert at ${rupees(target)} or less`;
      e.target.disabled = true;
    }));
  }
  return buttons;
}

// ---------- Tracked prices ----------

async function drawTracked() {
  const items = Object.values(await getTracked());
  const date = (at) => new Date(at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
  $('tracked').hidden = !items.length;
  $('tracked').querySelector('summary').textContent = `Tracked prices (${items.length})`;
  $('tracked').querySelector('ul').replaceChildren(...items.map(({ url, title, store, target, history, failed }) => {
    const now = history.at(-1);
    const low = history.reduce((a, b) => (b.price < a.price ? b : a));
    const text = `${rupees(now.price)} at ${store}, read ${date(now.at)}. Lowest of ${count(history.length, 'reading', 'readings')}: ${rupees(low.price)}. Alert at ${rupees(target)} or less.`;
    return named('li', now.price <= target ? 'low' : '',
      Object.assign(el('a', title), { href: url, target: '_blank' }),
      el('div', now.price <= target ? 'Target reached. ' : '', text, failed ? ' The last check could not read the page.' : ''),
      button('Stop tracking', () => untrack(url)));
  }));
}
await drawTracked();
chrome.storage.onChanged.addListener((changes) => changes.tracked && drawTracked());
$('check').addEventListener('click', async () => {
  $('check').disabled = true;
  $('check').textContent = 'Checking…';
  await checkTracked().catch(() => {});
  $('check').textContent = 'Check prices now';
  $('check').disabled = false;
});

// ---------- Helpers ----------

const capital = (text) => text[0].toUpperCase() + text.slice(1);

function named(tag, className, ...children) {
  return Object.assign(el(tag, ...children), { className });
}

function button(text, onClick) {
  const b = Object.assign(el('button', text), { type: 'button' });
  b.addEventListener('click', onClick);
  return b;
}

/** Text is always added as text, never as HTML, because it comes from web pages and from the model. */
function el(tag, ...children) {
  const node = document.createElement(tag);
  node.append(...children);
  return node;
}

function setStatus(text, offline = false) {
  $('status').textContent = text;
  $('status').classList.toggle('offline', offline);
}

// ---------- Header buttons ----------

$('copy').addEventListener('click', () => send({ type: 'log' }));

$('reset').addEventListener('click', () => {
  running?.abort(new Error('Stopped by you.'));
  done();
  const old = socket;
  connect(); // a new connection is a new chat
  old.close();
  document.querySelectorAll('.run').forEach((s) => s.remove());
  $('examples').hidden = false;
  $('copy').disabled = true;
});

connect();
