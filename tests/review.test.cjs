const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const proposal = { provider: 'youtube', id: '9oKl99PEbHw', artist: 'An artist', title: 'Track <7>',
  duration: 40, songKey: 'first', musicSegments: [[4, 16], [21, 35]], reviewId: '1'.repeat(32),
  audioScore: 0.8, videoScore: 0.9, qualityScore: 0.85, analysisMethod: 'classifier', confidence: 0.7 };
const nextProposal = { ...proposal, title: 'Next track', songKey: 'second', reviewId: '2'.repeat(32) };

function harness(pending = [proposal], scores = [{ login: 'sam', reviews: 3 }], stored = new Map()) {
  const elements = new Map(), mounts = [], audios = [];
  let click, pauses = 0;
  const root = {
    addEventListener(type, fn) { if (type === 'click') click = fn; }, removeEventListener() { click = undefined; },
    querySelector(k) {
      if (!elements.has(k)) elements.set(k, { replaceChildren() {}, focus() {}, setAttribute() {},
        classList: { add() {}, remove() {} } });
      return elements.get(k);
    },
  };
  const localStorage = {
    get length() { return stored.size; }, key: i => [...stored.keys()][i] ?? null,
    getItem: k => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, String(v)),
    removeItem: k => stored.delete(k),
  };
  const window = { localStorage, airsetPauseForReview() { pauses++; }, AirsetProviders: {
    parse: () => true, watchUrl: row => 'https://www.youtube.com/watch?v=' + row.id,
    mount: (frame, track, options) => {
      const calls = [];
      const player = { seek: t => calls.push(t), destroy: () => calls.push('destroyed') };
      mounts.push({ options, calls });
      return player;
    },
  } };
  const ctx = vm.createContext({ window, localStorage, URL, setTimeout, clearTimeout, AbortController, navigator: { onLine: true },
    fetch: async (url) => ({ ok: true, json: () => url.endsWith('pending.json') ? pending : scores }),
    document: { createElement() {
      const a = { setAttribute() {}, removeAttribute() {}, pause() {}, load() {}, play: async () => {} };
      audios.push(a);
      return a;
    } } });
  for (const file of ['matches.js', 'songs.js', 'review.js'])
    vm.runInContext(readFileSync(path.join(__dirname, '../web/', file), 'utf8'), ctx);
  return { root, api: window.AirsetReview, window, ctx, mounts, audios, pauses: () => pauses,
    press(action, gap, id, pointer = {}) {
      const event = { target: { closest: () => ({ dataset: { review: action, gap, id } }) },
        detail: 1, ...pointer, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
      click(event);
      return event;
    } };
}

test('both decisions disclose the public and personal grants and start unchecked', async () => {
  const { api, root } = harness();
  await api.render(root);
  const terms = 'https://github.com/culpen90/Airset/blob/v1.1.2/catalog/LICENSE.md';
  assert.ok(root.innerHTML.includes('href="' + terms + '"'));
  assert.match(root.innerHTML, /GitHub username will be public/);
  assert.match(root.innerHTML, /noncommercially with credit under CC BY-NC 4\.0/);
  assert.match(root.innerHTML, /Only culpen90 gets separate commercial permission/);
  const links = [...root.innerHTML.matchAll(/href="(https:\/\/github\.com\/culpen90\/Airset\/issues\/new[^"]+)"/g)]
    .map(m => new URL(m[1].replaceAll('&amp;', '&')));
  assert.equal(links.length, 2);
  for (const [index, link] of links.entries()) {
    assert.equal(link.pathname, '/culpen90/Airset/issues/new');
    assert.equal(link.searchParams.get('title'), 'Airset review: ' + ['approve', 'reject'][index] + ' ' + proposal.reviewId);
    const body = link.searchParams.get('body');
    assert.deepEqual(body.split('\n').filter(line => line.startsWith('- ')), [
      '- [ ] I checked the recording and its proposed audio cuts.',
      '- [ ] I license my review under CC BY-NC 4.0 and grant commercial use only to culpen90 ' +
        'under the [Airset data terms v1](' + terms + ').',
    ]);
    assert.match(body, /GitHub username will be public/);
  }
  assert.match(root.innerHTML, /Track &lt;7&gt;/);
  assert.match(root.innerHTML, /30 pts/);
  api.leave();
});

test('opening a review form advances once, including when the catalog still contains that proposal', async () => {
  const pending = [proposal, nextProposal], stored = new Map();
  const first = harness(pending, undefined, stored);
  await first.api.render(first.root);
  first.press('full');
  assert.equal(first.press('submit', undefined, proposal.reviewId, { timeStamp: 1000 }).defaultPrevented, false);
  assert.deepEqual(first.mounts[0].calls, ['destroyed']);
  assert.match(first.root.innerHTML, /<h2>Next track<\/h2>/);
  assert.match(first.root.innerHTML, /30 pts/);
  assert.equal(first.press('submit', undefined, proposal.reviewId).defaultPrevented, true);
  assert.equal(first.press('submit', undefined, nextProposal.reviewId, { detail: 2 }).defaultPrevented, true);
  // A newly rendered anchor can receive a fresh click count for the same double tap.
  assert.equal(first.press('submit', undefined, nextProposal.reviewId, { timeStamp: 1100 }).defaultPrevented, true);
  assert.match(first.root.innerHTML, /<h2>Next track<\/h2>/);
  first.api.leave();

  // A new app session receives the same server data until GitHub processes the issue.
  const reopened = harness(pending, undefined, stored);
  await reopened.api.render(reopened.root);
  assert.match(reopened.root.innerHTML, /<h2>Next track<\/h2>/);
  assert.doesNotMatch(reopened.root.innerHTML, /<h2>Track &lt;7&gt;<\/h2>/);
  reopened.press('restore', undefined, proposal.reviewId);
  assert.match(reopened.root.innerHTML, /<h2>Track &lt;7&gt;<\/h2>/);
  assert.equal(reopened.press('submit', undefined, proposal.reviewId).defaultPrevented, false);
  reopened.api.leave();
});

test('hiding the last form leaves no active decision, and a completed review cannot be restored', async () => {
  const pending = [proposal];
  const app = harness(pending);
  await app.api.render(app.root);
  app.press('submit', undefined, proposal.reviewId);
  assert.doesNotMatch(app.root.innerHTML, /data-review="submit"/);
  assert.match(app.root.innerHTML, /data-review="restore"/);
  pending.length = 0;
  await app.api.render(app.root);
  assert.doesNotMatch(app.root.innerHTML, /data-review="(?:submit|restore)"/);
  app.press('restore', undefined, proposal.reviewId);
  assert.doesNotMatch(app.root.innerHTML, /data-review="submit"/);
  app.api.leave();
});

test('full video retains dialogue, cut playback skips it and gap audition stops after context', async () => {
  const { api, root, press, mounts, pauses } = harness();
  await api.render(root);
  press('full');
  assert.equal(mounts[0].options.startTime, 0);
  mounts[0].options.onTime(18);
  assert.deepEqual(mounts[0].calls, []);
  press('song');
  assert.equal(mounts[1].options.startTime, 4);
  mounts[1].options.onTime(17);
  mounts[1].options.onTime(17.5);
  assert.deepEqual(mounts[1].calls, [21]);
  press('gap', 1);
  assert.equal(mounts[2].options.startTime, 14);
  mounts[2].options.onTime(23);
  assert.deepEqual(mounts[2].calls, ['destroyed']);
  assert.equal(pauses(), 3);
  api.leave();
});

test('audio-only previews discard stream resolutions after the listener leaves', async () => {
  const { api, root, press, window, audios } = harness();
  let finish;
  window.airsetResolveAudio = () => new Promise(r => { finish = r; });
  await api.render(root);
  press('song');
  await Promise.resolve();
  api.leave();
  finish('https://example.org/media');
  await new Promise(r => setImmediate(r));
  assert.equal(audios[0].src, undefined);
});

test('empty, offline and malformed queues have distinct states', async () => {
  const { api, root, ctx } = harness([], []);
  await api.render(root);
  assert.match(root.innerHTML, /All caught up/);
  ctx.navigator.onLine = false;
  await api.render(root);
  assert.match(root.innerHTML, /Connect to the internet/);
  api.leave();
  const bad = harness([{ ...proposal, reviewId: 'broken' }]);
  await bad.api.render(bad.root);
  assert.match(bad.root.innerHTML, /Could not load the review queue/);
  assert.match(bad.root.innerHTML, /30 pts/);
  bad.api.leave();
});

test('partial comparisons identify missing coverage and link to the Discogs release', async () => {
  const partial = harness([{ ...proposal, partialSearch: true, discogsUrl: 'https://www.discogs.com/release/1234-EP' }]);
  await partial.api.render(partial.root);
  assert.match(partial.root.innerHTML, /Some sources were unavailable/);
  assert.match(partial.root.innerHTML, /href="https:\/\/www\.discogs\.com\/release\/1234"/);
  partial.api.leave();

  const complete = harness([{ ...proposal, discogsUrl: 'https://discogs.com.example/release/1234' }]);
  await complete.api.render(complete.root);
  assert.doesNotMatch(complete.root.innerHTML, /Some sources were unavailable|Discogs release/);
  complete.api.leave();
});
