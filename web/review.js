// Pending proposals and scores come from the shared catalog. GitHub records the human decision.
(() => {
  'use strict';
  const base = 'https://raw.githubusercontent.com/culpen90/Airset/main/catalog/';
  const providers = window.AirsetProviders;
  const songs = window.AirsetSongs;
  const form = window.AirsetReviewForm;
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const clock = (s) => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  const percent = (s) => Number.isFinite(s) && s >= 0 && s <= 1 ? Math.round(s * 100) + '%' : 'Unavailable';
  const formPrefix = 'airset.reviewForm.';
  const sessionForms = new Set();
  let root, request, controller;
  let pending = null, queue = [], opened = [], leaderboard = [], index = 0, previewToken = 0;
  let lastFormClick = -Infinity;

  function formOpened(id) {
    if (sessionForms.has(id)) return true;
    try { return window.localStorage.getItem(formPrefix + id) === '1'; }
    catch { return false; }
  }

  function markForm(id, isOpen) {
    if (isOpen) sessionForms.add(id);
    else sessionForms.delete(id);
    try {
      if (isOpen) window.localStorage.setItem(formPrefix + id, '1');
      else window.localStorage.removeItem(formPrefix + id);
    } catch { /* The current session can still advance when storage is unavailable. */ }
  }

  function updateQueue(selectedId) {
    queue = [];
    opened = [];
    for (const row of pending || []) {
      if (formOpened(row.reviewId)) opened.push(row);
      else queue.push(row);
    }
    const selected = queue.findIndex(row => row.reviewId === selectedId);
    index = selected >= 0 ? selected : Math.max(0, Math.min(index, queue.length - 1));
  }

  function issueLink(row, decision) {
    const link = new URL('https://github.com/culpen90/Airset/issues/new');
    link.searchParams.set('title', 'Airset review: ' + decision + ' ' + row.reviewId);
    link.searchParams.set('body', [
      ...form.checks, '',
      'Your decision and GitHub username will be public. After listening, if you agree to both statements, ' +
        'change both [ ] to [x] and submit this issue.',
    ].join('\n'));
    return link.href;
  }
  function releaseLink(value) {
    // Emit a canonical numeric release URL even when the incoming link has a title slug.
    const match = /^https:\/\/(?:www\.)?discogs\.com\/release\/([1-9]\d*)(?:-[^/?#]*)?\/?(?:[?#].*)?$/i.exec(value || '');
    return match ? 'https://www.discogs.com/release/' + match[1] : '';
  }
  function skips(track) {
    const gaps = [];
    let last = 0;
    for (const [start, end] of track.musicSegments) {
      if (start > last) gaps.push([last, start]);
      last = end;
    }
    if (track.duration > last) gaps.push([last, track.duration]);
    return gaps;
  }
  function cleanQueue(rows) {
    return songs.readMatches(rows).map((track, i) => {
      const row = rows[i];
      if (!/^[a-f0-9]{32}$/.test(row.reviewId)) throw new Error('Invalid review ID');
      return { ...track, reviewId: row.reviewId, candidateTitle: String(row.candidateTitle || ''),
        audioScore: row.audioScore, videoScore: row.videoScore, qualityScore: row.qualityScore,
        analysisMethod: row.analysisMethod, confidence: row.analysisConfidence ?? row.confidence,
        partialSearch: row.partialSearch === true };
    });
  }
  function stopPreview() {
    previewToken++;
    if (controller) {
      controller.destroy();
      controller = null;
    }
    const frame = root?.querySelector('.review-preview');
    if (frame) { frame.replaceChildren(); frame.hidden = true; }
    const status = root?.querySelector('.preview-status');
    if (status) status.textContent = '';
    const stop = root?.querySelector('[data-review="stop"]');
    if (stop) stop.hidden = true;
  }

  function preview(mode, gapIndex) {
    stopPreview();
    window.airsetPauseForReview?.();
    const row = queue[index];
    const frame = root.querySelector('.review-preview');
    const status = root.querySelector('.preview-status');
    const token = previewToken;
    const gap = mode === 'gap' ? skips(row)[gapIndex] : null;
    const first = gap ? Math.max(0, gap[0] - 2) : mode === 'song' ? row.musicSegments[0][0] : 0;
    const until = gap ? Math.min(row.duration, gap[1] + 2) : Infinity;
    const caption = gap ? 'Checking skipped section ' + clock(gap[0]) + '–' + clock(gap[1]) :
      mode === 'song' ? 'Playing proposed song cut' : 'Playing full video';
    frame.hidden = false;
    root.querySelector('[data-review="stop"]').hidden = false;
    let lastSeek;
    function ended() {
      if (token !== previewToken) return;
      stopPreview();
      status.textContent = 'Preview finished.';
    }
    function onTime(time) {
      if (token !== previewToken || !Number.isFinite(time)) return;
      const position = mode === 'song' ? songs.songTime(row, time) : null;
      if (position?.ended || time >= until) { ended(); return; }
      if (position?.seek !== undefined) {
        if (lastSeek !== position.seek) { lastSeek = position.seek; controller?.seek(lastSeek); }
      } else {
        lastSeek = undefined;
      }
    }
    function videoPreview() {
      if (token !== previewToken) return;
      frame.classList.remove('review-audio');
      status.textContent = 'Loading preview…';
      try {
        controller = providers.mount(frame, row, {
          startTime: first, onTime, onEnded: ended,
          onState: (s) => {
            if (token === previewToken && ['playing', 'paused'].includes(s))
              status.textContent = s === 'playing' ? caption : 'Preview paused.';
          },
          onError: () => {
            if (token === previewToken) status.textContent = 'Preview unavailable here. Open the full video to listen.';
          },
        });
      } catch {
        status.textContent = 'Preview unavailable here. Open the full video to listen.';
      }
    }
    if (mode !== 'song' || !window.airsetResolveAudio) { videoPreview(); return; }

    frame.classList.add('review-audio');
    status.textContent = 'Loading the song audio…';
    const audio = document.createElement('audio');
    audio.controls = true;
    audio.setAttribute('aria-label', 'Proposed song audio');
    frame.replaceChildren(audio);
    controller = { seek: (t) => { audio.currentTime = t; }, destroy: () => {
      audio.onerror = null; audio.onloadedmetadata = null; audio.ontimeupdate = null;
      audio.onended = null; audio.onplaying = null; audio.onpause = null;
      audio.pause(); audio.removeAttribute('src'); audio.load();
    } };
    const audioController = controller;
    function fallback() {
      if (token === previewToken && controller === audioController) {
        audioController.destroy();
        videoPreview();
      }
    }
    audio.onloadedmetadata = () => {
      if (token !== previewToken) return;
      audio.currentTime = first;
      audio.play().catch(() => {
        if (token === previewToken && controller === audioController) status.textContent = 'Press play to hear the song cut.';
      });
    };
    audio.ontimeupdate = () => onTime(audio.currentTime);
    audio.onended = ended;
    audio.onerror = fallback;
    audio.onplaying = () => { status.textContent = caption; };
    audio.onpause = () => { status.textContent = 'Preview paused.'; };
    Promise.resolve().then(() => window.airsetResolveAudio(providers.watchUrl(row))).then((value) => {
      const url = new URL(value);
      if (url.protocol !== 'https:' || url.username || url.password) throw new Error();
      if (token === previewToken && controller === audioController) audio.src = url.href;
    }).catch(fallback);
  }

  function reviewCard() {
    const row = queue[index];
    const gaps = skips(row);
    const seconds = songs.length(row);
    const release = releaseLink(row.discogsUrl);
    const link = (decision, title) => '<a class="review-btn' + (decision === 'approve' ? ' positive' : '') +
      '" data-review="submit" data-id="' + row.reviewId + '" href="' + esc(issueLink(row, decision)) +
      '" target="_blank" rel="noopener">' + title + '</a>';
    return '<section class="review-card" aria-label="Pending song">' +
      '<div class="review-pager"><span>Song ' + (index + 1) + ' of ' + queue.length + '</span><div>' +
      '<button data-review="previous"' + (index === 0 ? ' disabled' : '') + '>Previous</button>' +
      '<button data-review="next"' + (index + 1 === queue.length ? ' disabled' : '') + '>Next</button></div></div>' +
      '<h2>' + esc(row.title) + '</h2><p class="review-artist">' + esc(row.artist) + '</p>' +
      '<p class="review-source">Video · ' + esc(row.candidateTitle || row.title) + ' · <a href="' +
      esc(providers.watchUrl(row)) + '" data-review="source" target="_blank" rel="noopener">Open full video</a>' +
      (release ? ' · <a href="' + release + '" target="_blank" rel="noopener">Discogs release</a>' : '') + '</p>' +
      '<dl class="review-metrics">' + [['Audio quality', row.audioScore], ['Video quality', row.videoScore],
        ['Combined', row.qualityScore]].map(([name, score]) => '<div><dt>' + name +
        '</dt><dd>' + percent(score) + '</dd></div>').join('') + '</dl>' +
      (row.partialSearch ? '<p class="review-detail">Some sources were unavailable during the quality comparison.</p>' : '') +
      '<h3>Proposed song cut</h3><p class="review-detail">' + clock(seconds) + ' of ' + clock(row.duration) +
      ' kept · ' + esc(({reference: 'Reference audio', classifier: 'Music classifier', uncertain: 'Low certainty'})[row.analysisMethod] || 'Audio analysis') +
      (Number.isFinite(row.confidence) ? ' · ' + percent(row.confidence) + ' confidence' : '') + '</p>' +
      '<div class="review-bar" aria-hidden="true">' + row.musicSegments.map(([a, b]) =>
        '<i style="left:' + (100 * a / row.duration) + '%;width:' + (100 * (b - a) / row.duration) + '%"></i>').join('') + '</div>' +
      (gaps.length ? '<p class="review-detail">Check each skipped section with two seconds of surrounding audio.</p>' +
        '<div class="review-cuts">' + gaps.map(([a, b], i) => '<button data-review="gap" data-gap="' + i +
        '" aria-label="Check skipped section ' + clock(a) + ' to ' + clock(b) + '">' + clock(a) + '–' + clock(b) +
        '</button>').join('') + '</div>' : '<p class="review-detail">The song uses the full recording.</p>') +
      '<div class="review-actions"><button class="review-btn" data-review="full">Watch full video</button>' +
      '<button class="review-btn" data-review="song">Hear song cut</button>' +
      '<button class="review-btn" data-review="stop" hidden>Stop preview</button></div>' +
      '<div class="review-preview" hidden></div><p class="preview-status" role="status"></p>' +
      '<div class="review-decision"><h3>Record your decision</h3><p class="review-detail">' +
      'Approve if the recording and cuts match. To finish, check both boxes on GitHub and submit the issue.</p>' +
      '<p class="review-detail">Your decision and GitHub username will be public. Anyone can reuse your review ' +
      'noncommercially with credit under CC BY-NC 4.0. Only culpen90 gets separate commercial permission. ' +
      '<a href="' + esc(form.termsUrl) + '" target="_blank" rel="noopener">Read the data terms</a>' +
      '</p><div class="review-actions">' +
      link('approve', 'Approve') + link('reject', 'Reject') + '</div></div></section>';
  }

  function openedForms() {
    if (!opened.length) return '';
    return '<details class="review-forms"><summary>Opened review forms (' + opened.length + ')</summary>' +
      '<p class="review-detail">Submit once on GitHub to record your review. If you closed a form before submitting, return the song to your queue.</p><ul>' +
      opened.map(row => '<li><span>' + esc(row.title) + ' · ' + esc(row.artist) + '</span> ' +
        '<button class="review-btn" data-review="restore" data-id="' + row.reviewId + '">Return to queue</button></li>').join('') +
      '</ul></details>';
  }

  function focusCard() {
    const heading = root.querySelector('.review-card h2');
    heading?.setAttribute('tabindex', '-1');
    (heading || root.querySelector('.review-forms summary'))?.focus();
  }
  function rankings() {
    if (leaderboard === null) return '<p>Scores could not load.</p>';
    if (!leaderboard.length) return '<p>The first recorded review opens the leaderboard.</p>';
    const total = leaderboard.reduce((acc, item) => acc + item.reviews, 0);
    const next = (Math.floor(total / 10) + 1) * 10;
    return '<p class="review-detail">Community progress · ' + total + ' of ' + next + ' reviews</p>' +
      '<progress aria-label="Community progress to the next ten reviews" max="10" value="' + total % 10 + '"></progress>' +
      '<ol>' + leaderboard.map(({ login, reviews }) => '<li><strong>' + esc(login) + '</strong><span>' +
        reviews * 10 + ' pts</span></li>').join('') + '</ol>';
  }
  function paint() {
    let card;
    if (pending === null) card = '<p>Could not load the review queue. Check your connection and refresh.</p>';
    else if (!queue.length && opened.length) card = '<p>You’ve opened a review form for every song in this batch.</p>';
    else if (!queue.length) card = '<p>All caught up. New song matches will appear here for review.</p>';
    else card = reviewCard();
    root.innerHTML = '<div class="review-heading"><h1>Review</h1><button class="review-btn" data-review="refresh">Refresh</button></div>' +
      '<div class="review-layout"><div>' + card + openedForms() + '</div><aside class="review-rank"><h2>Leaderboard</h2>' +
      '<p>Earn 10 points for each approval or rejection recorded under your GitHub account.</p>' +
      rankings() + '</aside></div>';
  }
  async function read(file, signal) {
    const response = await fetch(base + file + '.json', { credentials: 'omit', cache: 'no-cache', signal });
    if (!response.ok) throw new Error('Catalog unavailable');
    const body = await response.json();
    if (!Array.isArray(body)) throw new Error('Invalid catalog');
    return body;
  }
  async function refresh() {
    stopPreview();
    request?.abort();
    const active = request = new AbortController();
    const selectedId = queue[index]?.reviewId;
    pending = null;
    root.innerHTML = '<h1>Review</h1><p role="status">Loading the review queue and scores…</p>';
    if (navigator.onLine === false) {
      root.innerHTML = '<h1>Review</h1><p role="status">Connect to the internet to review songs and see scores.</p>' +
        '<button class="review-btn" data-review="refresh">Refresh</button>';
      return;
    }
    const timer = setTimeout(() => active.abort(), 20000);
    try {
      const [tracks, ranks] = await Promise.allSettled([
        read('pending', active.signal).then(cleanQueue),
        read('reviewers', active.signal).then(rows => rows.map(({ login, reviews }) => {
          if (typeof login !== 'string' || !Number.isSafeInteger(reviews) || reviews < 0) throw new Error('Invalid score');
          return { login, reviews };
        }).sort((a, b) => b.reviews - a.reviews || a.login.localeCompare(b.login))),
      ]);
      if (request !== active || !root) return;
      pending = tracks.status === 'fulfilled' ? tracks.value : null;
      updateQueue(selectedId);
      leaderboard = ranks.status === 'fulfilled' ? ranks.value : null;
      paint();
    } finally { clearTimeout(timer); }
  }
  function handleClick(event) {
    const target = event.target.closest('[data-review]');
    if (!target || target.disabled) return;
    switch (target.dataset.review) {
      case 'refresh': refresh(); break;
      case 'previous': case 'next':
        stopPreview();
        index += target.dataset.review === 'next' ? 1 : -1;
        paint();
        focusCard();
        break;
      case 'submit': {
        const id = target.dataset.id;
        // Repainting can put the next song's Approve button under a second tap.
        if (!pending || id !== queue[index]?.reviewId || formOpened(id) ||
            event.detail > 1 || event.timeStamp - lastFormClick < 650) {
          event.preventDefault();
          break;
        }
        if (Number.isFinite(event.timeStamp)) lastFormClick = event.timeStamp;
        // Keep the anchor's normal user-initiated navigation for the native hosts.
        stopPreview();
        markForm(id, true);
        updateQueue();
        paint();
        focusCard();
        break;
      }
      case 'restore': {
        const id = target.dataset.id;
        if (!opened.some(row => row.reviewId === id)) break;
        stopPreview();
        lastFormClick = -Infinity;
        markForm(id, false);
        updateQueue(id);
        paint();
        focusCard();
        break;
      }
      case 'stop': stopPreview(); break;
      case 'source': stopPreview(); window.airsetPauseForReview?.(); break;
      case 'song': case 'gap': case 'full': preview(target.dataset.review, Number(target.dataset.gap)); break;
    }
  }
  function syncForms(event) {
    if (event.key !== null && !event.key.startsWith(formPrefix)) return;
    if (event.key === null) sessionForms.clear();
    else sessionForms.delete(event.key.slice(formPrefix.length));
    if (!root || !pending) return;
    stopPreview();
    updateQueue(queue[index]?.reviewId);
    paint();
  }
  window.addEventListener?.('storage', syncForms);
  function leave() {
    stopPreview();
    request?.abort();
    request = null;
    root?.removeEventListener('click', handleClick);
    root = null;
  }
  function render(element) {
    leave();
    root = element;
    root.addEventListener('click', handleClick);
    return refresh();
  }
  window.AirsetReview = Object.freeze({ render, leave, stopPreview });
})();
