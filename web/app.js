(() => {
  'use strict';
  const $ = (selector) => document.querySelector(selector);
  const all = (selector) => Array.from(document.querySelectorAll(selector));
  const icon = window.airsetIcon;
  const providers = window.AirsetProviders;
  const catalog = window.AirsetCatalog;
  const esc = (text) =>
    String(text ?? '').replace(
      /[&<>"']/g,
      (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char],
    );
  const key = (track) => track.provider + ':' + track.id;
  const time = (value) => {
    const seconds = Math.max(0, Math.floor(Number(value) || 0));
    return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
  };
  const httpsUrl = (value) => {
    try {
      const url = new URL(value);
      return url.protocol === 'https:' && !url.username && !url.password ? url.href : '';
    } catch {
      return '';
    }
  };
  const audio = $('#audio');
  const modal = $('#modal');
  const content = $('#content');
  const search = $('#search');
  const genres = ['Electronic', 'Groove', 'Ambient', 'Live'];
  const sourceNames = providers.names;
  const navItems = [
    ['discover', 'discover', 'Discover'],
    ['saved', 'bookmark', 'Saved tracks'],
    ['history', 'history', 'Recently played'],
  ];
  const initialState = { saved: [], history: [], imports: [] };
  function loadLibrary() {
    try {
      const data = JSON.parse(localStorage.getItem('airset.library.v1'));
      if (!data || !Array.isArray(data.imports)) return initialState;
      return {
        imports: data.imports.filter((track) => {
          if (!track || typeof track.id !== 'string' || typeof track.title !== 'string') return false;
          try {
            return Boolean(providers.parse(providers.watchUrl(track)));
          } catch {
            return false;
          }
        }),
        saved: Array.isArray(data.saved) ? data.saved.filter((k) => typeof k === 'string') : [],
        history: Array.isArray(data.history) ? data.history.filter((k) => typeof k === 'string') : [],
      };
    } catch {
      return initialState;
    }
  }
  const library = loadLibrary();
  const tracks = new Map(library.imports.map((t) => [key(t), t]));
  catalog.forEach((t) => tracks.set(key(t), t));
  const featured = catalog.slice(0, 4);
  let queue = [...featured];
  let current = queue[0];
  let view = 'discover';
  let priorView = 'discover';
  let filter = 'all';
  let visibleTracks = [];
  let panel = '';
  let mode = 'audio';
  let playback = 'idle';
  let problem = '';
  let position = 0;
  let duration = current?.duration || 0;
  let generation = 0;
  let activeAudioGeneration = -1;
  let video = null;
  let audioNativeTried = false;
  let pendingSeek = 0;
  let noticeTimer;
  let importGeneration = 0;
  let searchSource = 'library';
  let remoteSearch = { query: '', source: '', status: 'idle', results: [] };
  let searchController;
  let searchTimer;
  const searchCache = new Map();
  let mountTimer;
  let dialogInitiator;
  const saved = (t) => !!t && library.saved.includes(key(t));

  function persist() {
    try {
      localStorage.setItem('airset.library.v1', JSON.stringify(library));
    } catch {
      notify('Device storage is unavailable. Changes will last for this session.');
    }
  }
  function notify(message) {
    $('#notice').textContent = message;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => {
      $('#notice').textContent = '';
    }, 3400);
  }
  const failedArtwork = new Set();
  const pendingArtwork = new Set();
  const localArt = (url) => /^art\/[\w-]+\.jpg$/.test(url) ? url : '';
  function artworkUrl(track) {
    const remote = httpsUrl(track.artwork);
    if (navigator.onLine !== false && remote && !failedArtwork.has(remote)) return remote;
    return localArt(track.fallbackArtwork) || localArt(track.artwork);
  }
  function cover(track) {
    const url = artworkUrl(track);
    const image = url ? '<img alt="" data-cover="' + esc(key(track)) + '" src="' + esc(url) + '">' : '';
    return '<span class="cover">' + icon('disk') + image + '</span>';
  }
  function updateCoverImages() {
    for (const image of all('img[data-cover]')) {
      const track = tracks.get(image.dataset.cover);
      if (!track) continue;
      const url = artworkUrl(track);
      if (url && url !== image.getAttribute('src')) image.src = url;
    }
  }
  // Vimeo returns its current CDN thumbnail in oEmbed. Resolve it once per launch.
  function loadVimeoArtwork() {
    if (navigator.onLine === false) return;
    for (const track of catalog) {
      if (track.provider !== 'vimeo' || track.artwork || pendingArtwork.has(track.id)) continue;
      pendingArtwork.add(track.id);
      providers.metadata(track).then(({ artwork }) => {
        track.artwork = httpsUrl(artwork);
        updateCoverImages();
      }).catch(() => {}).finally(() => pendingArtwork.delete(track.id));
    }
  }
  document.addEventListener(
    'error',
    (event) => {
      const image = event.target;
      if (!(image instanceof HTMLImageElement) || !image.matches('.cover img[data-cover]')) return;
      const remote = httpsUrl(image.getAttribute('src'));
      if (remote) failedArtwork.add(remote);
      const fallback = localArt(tracks.get(image.dataset.cover)?.fallbackArtwork);
      if (remote && fallback) image.src = fallback;
      else image.remove();
    },
    true,
  );
  window.addEventListener('online', () => {
    failedArtwork.clear();
    updateCoverImages();
    loadVimeoArtwork();
  });

  function sourceIcon(source) {
    return '<span class="source-icon ' + esc(source) + '">' + icon(source) + '</span>';
  }
  function filterBar() {
    return (
      '<div class="filters" aria-label="Filter by video source">' +
      ['all', ...Object.keys(sourceNames)]
        .map(
          (id) =>
            '<button class="filter ' +
            (filter === id ? 'selected' : '') +
            '" data-filter="' +
            esc(id) +
            '" aria-pressed="' +
            (filter === id) +
            '">' +
            esc(sourceNames[id] || 'All') +
            '</button>',
        )
        .join('') +
      '</div>'
    );
  }
  function row(t, context = 'list') {
    const id = esc(key(t));
    return (
      '<div class="track-row ' +
      (current && key(current) === key(t) ? 'current' : '') +
      '">' +
      '<button class="track-button" data-track="' +
      id +
      '" data-context="' +
      context +
      '" aria-label="Play ' +
      esc(t.title) +
      ' by ' +
      esc(t.artist) +
      '">' +
      cover(t) +
      '<span class="track-info"><strong>' +
      esc(t.title) +
      '</strong><small>' +
      esc(t.artist || sourceNames[t.provider]) +
      '</small></span></button>' +
      '<span class="source-label" title="' +
      esc(sourceNames[t.provider]) +
      '">' +
      sourceIcon(t.provider) +
      '<span>' +
      esc(sourceNames[t.provider]) +
      '</span></span>' +
      '<span class="time-label">' +
      (t.duration ? time(t.duration) : '') +
      '</span>' +
      '<button class="icon-button ' +
      (saved(t) ? 'saved' : '') +
      '" data-save="' +
      id +
      '" aria-pressed="' +
      saved(t) +
      '" aria-label="' +
      (saved(t) ? 'Unsave ' : 'Save ') +
      esc(t.title) +
      '">' +
      icon('bookmark', saved(t)) +
      '</button></div>'
    );
  }
  function empty(title, message, action = '', label = '') {
    return (
      '<div class="empty">' +
      icon('disk') +
      '<strong>' +
      esc(title) +
      '</strong><p>' +
      esc(message) +
      '</p>' +
      (action
        ? '<button class="pill-button secondary" data-action="' + action + '">' + esc(label) + '</button>'
        : '') +
      '</div>'
    );
  }
  const rows = (list) =>
    list.length
      ? '<div class="tracks">' + list.map((t) => row(t)).join('') + '</div>'
      : empty('No tracks here yet', 'Try another source or add a music link.');
  const totalMinutes = (list) => Math.round(list.reduce((n, t) => n + (t.duration || 0), 0) / 60);
  const trackCount = (list) => list.length + (list.length === 1 ? ' track' : ' tracks');
  function nav() {
    $('#main-nav').innerHTML = navItems
      .map(
        ([id, glyph, title]) =>
          '<button class="nav-button ' +
          (view === id ? 'active' : '') +
          '" data-view="' +
          id +
          '">' +
          icon(glyph) +
          title +
          '</button>',
      )
      .join('');
    $('#source-nav').innerHTML = Object.entries(sourceNames)
      .map(
        ([id, title]) =>
          '<button class="nav-button ' +
          (view === id ? 'active' : '') +
          '" data-view="' +
          id +
          '">' +
          sourceIcon(id) +
          esc(title) +
          '</button>',
      )
      .join('');
    $('#mobile-nav').innerHTML = navItems
      .concat([['queue', 'queue', 'Queue']])
      .map(
        ([id, glyph, title]) =>
          '<button class="' +
          (view === id || panel === id ? 'active' : '') +
          '" ' +
          (id === 'queue' ? 'data-action' : 'data-view') +
          '="' +
          id +
          '">' +
          icon(glyph) +
          (id === 'saved' ? 'Saved' : id === 'history' ? 'Recent' : title) +
          '</button>',
      )
      .join('');
  }
  function discover() {
    const genreCards = genres
      .filter((g) => catalog.some((t) => t.genre === g))
      .map(
        (g) =>
          '<button class="collection" data-view="collection-' +
          g +
          '" aria-label="Open ' +
          g +
          ' collection"><img alt="" src="art/' +
          g.toLowerCase() +
          '.jpg"><span class="collection-title">' +
          g +
          '</span>' +
          icon('arrow') +
          '</button>',
      )
      .join('');
    visibleTracks = catalog.filter((t) => filter === 'all' || filter === t.provider);
    return (
      '<h1>Discover</h1><section class="hero" aria-label="Featured mix, After Hours"><img class="hero-art" alt="" src="art/hero.jpg"><div class="hero-copy">' +
      '<p class="eyebrow">' +
      icon('mix') +
      ' Featured mix</p><h2><span>After</span><span>Hours</span></h2>' +
      '<div class="hero-actions"><button class="pill-button" data-action="featured">' +
      icon('play') +
      'Play mix</button><button class="hero-details" data-view="featured">' +
      trackCount(featured) +
      '</button></div></div></section>' +
      (genreCards
        ? '<div class="section-heading"><h2>Collections</h2></div><div class="collections">' +
          genreCards +
          '</div>'
        : '') +
      '<div class="section-heading"><h2>Track library</h2>' +
      filterBar() +
      '</div>' +
      rows(visibleTracks)
    );
  }
  function externalSearchUrl(source, query) {
    const q = encodeURIComponent(query);
    return {
      youtube: 'https://www.youtube.com/results?search_query=' + q,
      vimeo: 'https://vimeo.com/search?q=' + q,
      dailymotion: 'https://www.dailymotion.com/search/' + q + '/videos',
    }[source];
  }
  function searchAdapter(source) {
    if (source === 'youtube') return window.airsetSearchYouTube;
    if (source === 'dailymotion') return providers.searchDailymotion;
  }
  function updateSearch(delay = 0) {
    clearTimeout(searchTimer);
    searchController?.abort();
    const query = search.value.trim(),
      source = searchSource;
    const adapter = searchAdapter(source);
    if (!query || !adapter || providers.parse(query)) return;
    const cacheKey = source + ' ' + query;
    if (searchCache.has(cacheKey)) {
      remoteSearch = { query, source, status: 'done', results: searchCache.get(cacheKey) };
      return;
    }
    const request = { query, source, status: 'loading', results: [] };
    remoteSearch = request;
    const controller = new AbortController();
    searchController = controller;
    searchTimer = setTimeout(async () => {
      try {
        const result =
          source === 'dailymotion'
            ? await adapter(query, { signal: controller.signal })
            : await adapter(query);
        if (controller.signal.aborted) return;
        request.results = result
          .filter((t) => t && t.provider === source && t.title && providers.parse(providers.watchUrl(t)))
          .map((t) => tracks.get(key(t)) || t);
        request.status = 'done';
        if (searchCache.size >= 16) searchCache.delete(searchCache.keys().next().value);
        searchCache.set(cacheKey, request.results);
      } catch {
        if (controller.signal.aborted) return;
        request.status = 'error';
      }
      if (view === 'search' && remoteSearch === request) renderPage();
    }, delay);
  }
  function searchPage() {
    const query = search.value.trim();
    const terms = query.toLocaleLowerCase().split(/\s+/);
    if (providers.parse(query))
      return (
        '<h1>Music link</h1>' +
        empty(
          'Add this track',
          'Open the link in Airset to listen and save it to your library.',
          'import-search',
          'Open link',
        )
      );
    const tabs =
      '<div class="filters search-sources" aria-label="Search in">' +
      ['library', 'youtube', 'vimeo', 'dailymotion']
        .map(
          (id) =>
            '<button class="filter ' +
            (searchSource === id ? 'selected' : '') +
            '" data-search-source="' +
            id +
            '" aria-pressed="' +
            (searchSource === id) +
            '">' +
            (sourceNames[id] || 'Library') +
            '</button>',
        )
        .join('') +
      '</div>';
    if (searchSource === 'library') {
      visibleTracks = [...tracks.values()].filter((t) =>
        terms.every((term) =>
          (t.title + ' ' + t.artist + ' ' + (t.genre || '') + ' ' + sourceNames[t.provider])
            .toLocaleLowerCase()
            .includes(term),
        ),
      );
      return (
        '<h1>Search</h1>' +
        tabs +
        (visibleTracks.length
          ? rows(visibleTracks)
          : empty('No matching tracks', 'Choose a video service above to search beyond your library.'))
      );
    }
    const source = sourceNames[searchSource];
    const link =
      '<div class="external-search"><a href="' +
      esc(externalSearchUrl(searchSource, query)) +
      '" target="_blank" rel="noopener">Search on ' +
      source +
      icon('external') +
      '</a></div>';
    if (!searchAdapter(searchSource)) {
      visibleTracks = [];
      return (
        '<h1>Search</h1>' +
        tabs +
        '<p class="dialog-copy">Open ' +
        source +
        ' search to find a video and add it to Airset.</p>' +
        link
      );
    }
    const result = remoteSearch;
    visibleTracks = result.source === searchSource && result.query === query ? result.results : [];
    const status =
      result.status === 'error'
        ? empty(
            'Search is unavailable',
            'Retry the search or open ' + source + ' below.',
            'retry-search',
            'Retry',
          )
        : result.status === 'loading'
          ? '<p class="dialog-copy" role="status">Searching ' + source + '…</p>'
          : empty('No tracks found', 'Try a different artist or title.');
    return '<h1>Search</h1>' + tabs + (visibleTracks.length ? rows(visibleTracks) : status) + link;
  }
  function preserveButtonFocus() {
    const button = document.activeElement?.closest('button');
    const region = button?.closest('main,nav,.queue-rows');
    if (!region) return () => {};
    const attribute = [...button.attributes].find((a) => a.name.startsWith('data-'));
    if (!attribute) return () => {};
    const sameType = 'button[' + attribute.name + ']';
    const previousIndex = [...region.querySelectorAll(sameType)].indexOf(button);
    return () => {
      if (button.isConnected) return;
      const container = region.isConnected ? region : region.matches('.queue-rows') ? $('.queue-rows') : null;
      if (!container) return;
      const candidates = [...container.querySelectorAll(sameType)];
      const replacement =
        candidates.find((el) => el.getAttribute(attribute.name) === attribute.value) ||
        candidates[Math.min(previousIndex, candidates.length - 1)] ||
        container.querySelector('button');
      replacement?.focus({ preventScroll: true });
    };
  }
  function renderPage() {
    const restoreFocus = preserveButtonFocus();
    let html;
    if (view === 'discover') html = discover();
    else if (view === 'search') html = searchPage();
    else {
      let title, description, list;
      if (view === 'saved' || view === 'history') {
        title = view === 'saved' ? 'Saved tracks' : 'Recently played';
        list = library[view === 'saved' ? 'saved' : 'history'].map((k) => tracks.get(k)).filter(Boolean);
      } else if (view === 'featured') {
        title = 'After Hours';
        list = featured;
        description = 'Featured mix';
      } else if (view.startsWith('collection-')) {
        title = view.slice(11);
        list = catalog.filter((t) => t.genre === title);
        description = 'Collection';
      } else {
        title = sourceNames[view];
        list = [...tracks.values()].filter((t) => t.provider === view);
      }
      visibleTracks = list;
      html =
        '<button class="breadcrumb" data-view="discover">‹ Discover</button><h1>' +
        esc(title) +
        '</h1>' +
        (list.length
          ? '<p class="page-subtitle">' +
            (description ? esc(description) + ' · ' : '') +
            trackCount(list) +
            (totalMinutes(list) ? ' · ' + totalMinutes(list) + ' min' : '') +
            '</p>'
          : '') +
        (list.length
          ? '<button class="pill-button" data-action="play-list">' +
            icon('play') +
            'Play all</button><div class="section-heading"><h2>Tracks</h2></div>' +
            rows(list)
          : view === 'saved'
            ? empty(
                'Keep your favorites here',
                'Use the bookmark beside any track or save a music link.',
                'import',
                'Add link',
              )
            : empty(
                'Your listening history',
                'Play a track and it will appear here.',
                'discover',
                'Browse tracks',
              ));
    }
    content.innerHTML = '<div class="page">' + html + '</div>';
    nav();
    restoreFocus();
  }
  function navigate(id) {
    if (panel) closePanel();
    view = id;
    filter = 'all';
    clearTimeout(searchTimer);
    searchController?.abort();
    if (id !== 'search') search.value = '';
    renderPage();
    content.scrollTop = 0;
  }
  function rememberTrack(t) {
    const id = key(t);
    if (!tracks.has(id)) {
      tracks.set(id, t);
      library.imports.push(t);
    }
  }
  function findTrack(id) {
    return tracks.get(id) || visibleTracks.find((t) => key(t) === id) || queue.find((t) => key(t) === id);
  }
  function recordPlay() {
    if (!current) return;
    const id = key(current);
    if (library.history[0] === id) return;
    library.history = [id, ...library.history.filter((k) => k !== id)].slice(0, 200);
    persist();
    if (view === 'history') renderPage();
  }
  function toggleSaved(t) {
    if (!t) return;
    rememberTrack(t);
    const id = key(t);
    library.saved = saved(t) ? library.saved.filter((k) => k !== id) : [id, ...library.saved];
    persist();
    renderPage();
    syncPlayer();
    if (panel === 'queue') showQueue();
    notify(saved(t) ? 'Saved to your library' : 'Removed from saved tracks');
  }
  function setPlayback(state, message = '') {
    if (state !== 'loading') clearTimeout(mountTimer);
    playback = state;
    problem = message;
    syncPlayer();
  }
  function syncTime() {
    const max = Number.isFinite(duration) ? duration : 0;
    const currentTime = Number.isFinite(position) ? position : 0;
    all('.elapsed').forEach((n) => (n.textContent = time(currentTime)));
    all('.duration').forEach((n) => (n.textContent = time(max)));
    all('.seek').forEach((n) => {
      n.max = String(max || 1);
      n.value = String(Math.min(currentTime, max));
      n.disabled = !max || (mode === 'audio' && !audio.currentSrc) || (mode === 'video' && !video);
      n.style.setProperty('--progress', (max ? (100 * currentTime) / max : 0) + '%');
    });
  }
  function syncPlayer() {
    if (!current) return;
    const playing = playback === 'playing',
      waiting = playback === 'loading';
    $('#player-summary').innerHTML =
      cover(current) +
      '<span class="track-info"><strong>' +
      esc(current.title) +
      '</strong><small>' +
      esc(
        waiting ? 'Loading…' : problem ? 'Playback options' : current.artist || sourceNames[current.provider],
      ) +
      '</small></span>';
    all('[data-action="play"]').forEach((n) => {
      n.innerHTML = icon(playing || waiting ? 'pause' : 'play');
      n.setAttribute('aria-label', playing || waiting ? 'Pause' : 'Play');
    });
    const saveButton = $('.footer-save');
    saveButton.innerHTML = icon('bookmark', saved(current));
    saveButton.classList.toggle('saved', saved(current));
    saveButton.setAttribute('aria-label', saved(current) ? 'Remove from saved tracks' : 'Save current track');
    saveButton.setAttribute('aria-pressed', String(saved(current)));
    const idx = queue.findIndex((t) => key(t) === key(current));
    all('[data-action="next"]').forEach((n) => (n.disabled = idx < 0 || idx >= queue.length - 1));
    all('[data-action="prev"]').forEach((n) => (n.disabled = idx <= 0 && playback === 'idle'));
    $('#queue-count').textContent = queue.length;
    const status = $('.audio-status');
    if (status)
      status.textContent =
        problem || (waiting ? 'Loading ' + (mode === 'audio' ? 'audio' : 'video') + '…' : '');
    syncTime();
  }
  function resetMedia() {
    generation++;
    clearTimeout(mountTimer);
    activeAudioGeneration = -1;
    const previousVideo = video;
    video = null;
    previousVideo?.destroy();
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    return generation;
  }
  function mediaFailure(message) {
    resetMedia();
    setPlayback('error', message);
    if (panel === '' && mode === 'audio') showPlayer();
  }
  function setSession() {
    if (!('mediaSession' in navigator) || !window.MediaMetadata) return;
    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: current.title,
        artist: current.artist,
        album: 'Airset',
      });
    } catch {
      /* Some embedded browsers expose a partial Media Session API. */
    }
  }
  async function startAudio(at = 0, autoplay = true, forceNative = false) {
    if (!current) return;
    const epoch = resetMedia();
    mode = 'audio';
    position = Math.max(0, at);
    pendingSeek = position;
    duration = current.duration || 0;
    audioNativeTried = forceNative;
    if (panel === 'player') renderPlayer();
    if (!autoplay) {
      setPlayback('paused');
      return;
    }
    setPlayback('loading');
    setSession();
    let src = forceNative ? '' : httpsUrl(current.audioUrl);
    if (!src) {
      try {
        audioNativeTried = true;
        if (!window.airsetResolveAudio) throw new Error();
        src = httpsUrl(await window.airsetResolveAudio(providers.watchUrl(current)));
        if (!src) throw new Error();
      } catch {
        if (epoch === generation)
          mediaFailure(
            'Audio is unavailable for this link. Choose Video to play it with ' +
              sourceNames[current.provider] +
              '.',
          );
        return;
      }
    }
    if (epoch !== generation) return;
    activeAudioGeneration = epoch;
    audio.src = src;
    mountTimer = setTimeout(() => {
      if (epoch === generation && playback === 'loading') recoverAudio();
    }, 22000);
    try {
      await audio.play();
    } catch (err) {
      if (epoch !== generation || playback === 'error') return;
      if (err.name === 'NotAllowedError') setPlayback('paused', 'Press Play to start listening.');
      else if (err.name !== 'AbortError') recoverAudio();
    }
  }
  function recoverAudio() {
    if (!audioNativeTried && window.airsetResolveAudio && navigator.onLine !== false) {
      startAudio(position, true, true);
    } else {
      mediaFailure(
        navigator.onLine === false
          ? 'You’re offline. Reconnect and press Play to retry.'
          : 'This audio stream could not be played. Press Play to retry, or choose Video.',
      );
    }
  }
  audio.addEventListener('error', () => {
    if (activeAudioGeneration === generation && audio.hasAttribute('src')) recoverAudio();
  });
  audio.addEventListener('loadedmetadata', () => {
    if (activeAudioGeneration !== generation) return;
    if (Number.isFinite(audio.duration)) duration = audio.duration;
    if (pendingSeek && duration) {
      try {
        audio.currentTime = Math.min(pendingSeek, Math.max(0, duration - 0.2));
      } catch {}
    }
    pendingSeek = 0;
    syncTime();
  });
  audio.addEventListener('timeupdate', () => {
    if (activeAudioGeneration === generation) {
      if (!pendingSeek) position = audio.currentTime;
      syncTime();
    }
  });
  audio.addEventListener('playing', () => {
    if (activeAudioGeneration === generation) {
      setPlayback('playing');
      recordPlay();
    }
  });
  audio.addEventListener('pause', () => {
    if (activeAudioGeneration === generation && !audio.ended && !audio.error && audio.paused)
      setPlayback('paused');
  });
  audio.addEventListener('ended', () => {
    if (activeAudioGeneration === generation) ended();
  });
  function ended() {
    const idx = queue.findIndex((t) => key(t) === key(current));
    if (idx >= 0 && idx + 1 < queue.length) selectTrack(queue[idx + 1], queue);
    else {
      position = duration;
      setPlayback('ended');
    }
  }
  function selectTrack(t, list) {
    if (!t) return;
    rememberTrack(t);
    current = t;
    queue = list.length ? [...list] : [t];
    duration = t.duration || 0;
    position = 0;
    if (panel === 'import' || panel === 'queue') closePanel(false);
    renderPage();
    if (mode === 'video') startVideo(0);
    else startAudio(0);
  }
  function setPosition(value) {
    position = Math.min(Math.max(0, value), duration || value);
    if (mode === 'video') video?.seek?.(position);
    else if (audio.currentSrc && audio.readyState) {
      try {
        audio.currentTime = position;
      } catch {}
    } else pendingSeek = position;
    syncTime();
  }
  function previous() {
    const idx = queue.findIndex((t) => key(t) === key(current));
    if (position > 3 || idx < 1) setPosition(0);
    else selectTrack(queue[idx - 1], queue);
  }
  function next() {
    const idx = queue.findIndex((t) => key(t) === key(current));
    if (idx >= 0 && idx + 1 < queue.length) selectTrack(queue[idx + 1], queue);
  }
  function requestPause() {
    if (mode === 'video') {
      video?.pause();
    } else if (playback === 'loading') {
      resetMedia();
    } else {
      audio.pause();
    }
    setPlayback('paused');
  }
  function requestPlay() {
    if (!current || playback === 'playing' || playback === 'loading') return;
    if (mode === 'video') {
      if (video && playback !== 'error') video.play();
      else startVideo(position);
    } else {
      if (playback === 'ended') position = 0;
      if (!audio.currentSrc || playback === 'error') startAudio(position);
      else {
        const epoch = generation;
        audio.play().catch((error) => {
          if (epoch === generation && error.name !== 'AbortError')
            mediaFailure('Could not resume the audio. Press Play to try again.');
        });
      }
    }
  }
  function playPause() {
    if (playback === 'playing' || playback === 'loading') requestPause();
    else requestPlay();
  }

  function openPanel(name, wide = false) {
    if (!modal.open) {
      dialogInitiator = document.activeElement;
      modal.showModal();
    }
    panel = name;
    modal.classList.toggle('wide', wide);
    requestAnimationFrame(() => {
      if (modal.open && (document.activeElement === modal || !modal.contains(document.activeElement))) {
        modal.querySelector('button,input')?.focus({ preventScroll: true });
      }
    });
    nav();
  }
  function closePanel(resume = true) {
    if (!panel) return;
    const leavingVideo = panel === 'player' && mode === 'video';
    const shouldPlay = ['playing', 'loading'].includes(playback);
    panel = '';
    importGeneration++;
    modal.close();
    $('#modal-body').replaceChildren();
    nav();
    if (leavingVideo) startAudio(position, resume && shouldPlay);
    if (dialogInitiator?.isConnected) dialogInitiator.focus({ preventScroll: true });
  }
  function dialogHead(title) {
    return (
      '<div class="dialog-head"><h2 id="dialog-title">' +
      esc(title) +
      '</h2><button class="icon-button" data-action="close" aria-label="Close">' +
      icon('close') +
      '</button></div>'
    );
  }
  function renderPlayer() {
    if (!current) return;
    const watching = mode === 'video';
    modal.classList.toggle('wide', watching);
    const source = sourceNames[current.provider];
    const creditUrl = httpsUrl(current.licenseUrl);
    const credit = current.credit
      ? '<p class="credit">' +
        esc(current.credit) +
        (creditUrl ? ' · <a href="' + esc(creditUrl) + '" target="_blank" rel="noopener">License</a>' : '') +
        '</p>'
      : '';
    const modes =
      '<div class="player-modes" aria-label="Playback mode"><button data-action="listen" class="' +
      (!watching ? 'active' : '') +
      '" aria-pressed="' +
      !watching +
      '">' +
      icon('headphones') +
      'Audio</button><button data-action="watch" class="' +
      (watching ? 'active' : '') +
      '" aria-pressed="' +
      watching +
      '">' +
      icon('video') +
      'Video</button></div>';
    const videoQueue =
      watching && queue.length > 1
        ? '<div class="video-queue-controls"><button class="video-button" data-action="prev">' +
          icon('previous') +
          'Previous</button><button class="video-button" data-action="next">Next' +
          icon('next') +
          '</button></div>'
        : '';
    const controls =
      '<div class="big-timeline"><span class="elapsed"></span><input type="range" class="seek" min="0" step="0.1" value="0" aria-label="Seek audio"><span class="duration"></span></div>' +
      '<div class="player-controls"><button class="icon-button" data-action="prev" aria-label="Previous track">' +
      icon('previous') +
      '</button><button class="play-button" data-action="play" aria-label="Play"></button><button class="icon-button" data-action="next" aria-label="Next track">' +
      icon('next') +
      '</button></div>';
    $('#modal-body').innerHTML =
      dialogHead('Now playing') +
      modes +
      (watching ? '<div id="video-mount"></div>' : '<div class="player-art">' + cover(current) + '</div>') +
      '<div class="player-data"><h3>' +
      esc(current.title) +
      '</h3><p>' +
      esc(current.artist || source) +
      '</p></div>' +
      (watching ? videoQueue : controls) +
      '<p class="audio-status" role="status"></p><div class="player-links">' +
      '<a data-open-video href="' +
      esc(providers.watchUrl(current)) +
      '" target="_blank" rel="noopener">Open on ' +
      esc(source) +
      icon('external') +
      '</a>' +
      (httpsUrl(current.audioSource)
        ? '<a href="' +
          esc(current.audioSource) +
          '" target="_blank" rel="noopener">Audio source' +
          icon('external') +
          '</a>'
        : '') +
      '</div>' +
      credit;
    syncPlayer();
  }
  function showPlayer() {
    if (panel === 'player' && modal.open) return;
    openPanel('player', mode === 'video');
    renderPlayer();
  }
  function startVideo(at = position) {
    if (!current) return;
    const epoch = resetMedia();
    mode = 'video';
    position = at;
    problem = '';
    playback = 'loading';
    openPanel('player', true);
    renderPlayer();
    video = providers.mount($('#video-mount'), current, {
      startTime: at,
      onTime(seconds) {
        if (epoch === generation && Number.isFinite(seconds)) {
          position = seconds;
          syncTime();
        }
      },
      onState(state) {
        if (epoch !== generation) return;
        clearTimeout(mountTimer);
        if (state === 'playing') recordPlay();
        setPlayback(state === 'ready' ? 'paused' : state);
      },
      onError(message) {
        if (epoch === generation) {
          clearTimeout(mountTimer);
          setPlayback('error', message + ' Use the source link below.');
        }
      },
      onEnded() {
        if (epoch === generation) ended();
      },
    });
    mountTimer = setTimeout(() => {
      if (epoch === generation && playback === 'loading')
        setPlayback('paused', 'Use the video controls to play, or open the source below.');
    }, 30000);
  }
  function showQueue() {
    const restoreFocus = preserveButtonFocus();
    if (panel === 'player' && mode === 'video') closePanel();
    openPanel('queue');
    $('#modal-body').innerHTML =
      dialogHead('Play queue') +
      '<p class="dialog-copy">' +
      trackCount(queue) +
      '</p><div class="queue-rows">' +
      queue.map((t) => row(t, 'queue')).join('') +
      '</div>';
    restoreFocus();
  }
  function showImport(value = '') {
    if (panel === 'player' && mode === 'video') closePanel();
    openPanel('import');
    importGeneration++;
    $('#modal-body').innerHTML =
      dialogHead('Add a music link') +
      '<p class="dialog-copy">Paste a YouTube, Vimeo, or Dailymotion video to add it to your saved tracks.</p>' +
      '<form id="import-form"><label class="form-row">Video link<input id="video-link" type="text" inputmode="url" autocapitalize="off" autocomplete="off" spellcheck="false" required placeholder="Paste a video link"></label>' +
      '<label class="form-row">Track title <input id="link-title" type="text" maxlength="240" placeholder="Use the video title"></label>' +
      '<p id="link-feedback" class="dialog-copy" role="status"></p><p id="link-error" class="form-error" role="alert"></p>' +
      '<div class="form-actions"><button type="submit" value="save" class="pill-button secondary">Save</button><button type="submit" value="play" class="pill-button">' +
      icon('play') +
      'Save &amp; play</button></div></form>';
    const field = $('#video-link');
    field.value = value;
    let meta = null;
    let lookup;
    function inspect() {
      const ticket = ++importGeneration;
      meta = null;
      lookup = null;
      $('#link-error').textContent = '';
      const parsed = providers.parse(field.value);
      const titleInput = $('#link-title');
      titleInput.closest('label').hidden = false;
      titleInput.placeholder = 'Use the video title';
      const feedback = $('#link-feedback');
      if (!parsed) {
        feedback.textContent = '';
        return;
      }
      const known = tracks.get(key(parsed));
      if (known && (!parsed.hash || parsed.hash === known.hash || catalog.includes(known))) {
        meta = known;
        titleInput.closest('label').hidden = catalog.includes(known);
        titleInput.placeholder = known.title;
        feedback.textContent = known.title + ' · ' + known.artist;
        return;
      }
      feedback.textContent = 'Looking up video details…';
      lookup = providers.metadata(parsed);
      lookup
        .then((data) => {
          if (ticket !== importGeneration || panel !== 'import') return;
          meta = data;
          $('#link-title').placeholder = data.title;
          feedback.textContent = data.title + ' · ' + data.artist;
        })
        .catch(() => {
          if (ticket === importGeneration && panel === 'import')
            feedback.textContent = 'You can enter a title or use the video ID.';
        });
    }
    field.addEventListener('input', inspect);
    $('#import-form').addEventListener('submit', (event) => {
      event.preventDefault();
      const parsed = providers.parse(field.value);
      if (!parsed) {
        $('#link-error').textContent = 'Enter a video link from YouTube, Vimeo, or Dailymotion.';
        field.focus();
        return;
      }
      const id = key(parsed),
        existing = tracks.get(id);
      const title = $('#link-title').value.trim();
      const track = existing || {
        ...parsed,
        title: title || meta?.title || sourceNames[parsed.provider] + ' · ' + parsed.id,
        artist: meta?.artist || sourceNames[parsed.provider],
        artwork: meta?.artwork || '',
        duration: meta?.duration || 0,
      };
      if (!existing) {
        tracks.set(id, track);
        library.imports.push(track);
      }
      const editable = library.imports.includes(track);
      if (editable && parsed.hash) track.hash = parsed.hash;
      if (editable && title) {
        track.title = title;
        track.customTitle = true;
      }
      if (!saved(track)) library.saved.unshift(id);
      persist();
      const play = event.submitter?.value === 'play';
      closePanel();
      notify('Saved to your library');
      if (play) selectTrack(track, [track]);
      else navigate('saved');
      if (lookup && editable) {
        const requestedURL = providers.watchUrl(track);
        lookup
          .then((data) => {
            if (providers.watchUrl(track) !== requestedURL) return;
            track.artist = data.artist;
            track.artwork = data.artwork;
            track.duration = data.duration;
            if (!track.customTitle) track.title = data.title;
            persist();
            renderPage();
            syncPlayer();
            if (panel === 'player' && mode === 'audio') renderPlayer();
          })
          .catch(() => {});
      }
    });
    field.focus();
    if (value) inspect();
  }

  function action(id) {
    switch (id) {
      case 'retry-search':
        updateSearch();
        renderPage();
        break;
      case 'import':
        showImport();
        break;
      case 'import-search':
        showImport(search.value.trim());
        break;
      case 'discover':
        navigate('discover');
        break;
      case 'play-list':
        selectTrack(visibleTracks[0], visibleTracks);
        break;
      case 'featured':
        selectTrack(featured[0], featured);
        break;
      case 'player':
        showPlayer();
        break;
      case 'queue':
        showQueue();
        break;
      case 'close':
        closePanel();
        break;
      case 'play':
        playPause();
        break;
      case 'next':
        next();
        break;
      case 'prev':
        previous();
        break;
      case 'save-current':
        toggleSaved(current);
        break;
      case 'watch':
        if (mode !== 'video' || playback === 'error') startVideo(position);
        break;
      case 'listen':
        if (mode === 'video') startAudio(position, true);
        break;
    }
  }
  document.addEventListener('click', (event) => {
    if (event.target.closest('a[data-open-video],a.provider-link')) {
      if (playback === 'playing' || playback === 'loading') requestPause();
    }
    const target = event.target.closest('button');
    if (!target || target.disabled) return;
    if (target.dataset.action) action(target.dataset.action);
    else if (target.dataset.view) navigate(target.dataset.view);
    else if (target.dataset.searchSource) {
      searchSource = target.dataset.searchSource;
      updateSearch();
      renderPage();
    } else if (target.dataset.filter) {
      filter = target.dataset.filter;
      renderPage();
    } else if (target.dataset.track)
      selectTrack(
        findTrack(target.dataset.track),
        target.dataset.context === 'queue' ? queue : visibleTracks,
      );
    else if (target.dataset.save) toggleSaved(findTrack(target.dataset.save));
  });
  document.addEventListener('input', (event) => {
    if (event.target.matches('.seek')) setPosition(Number(event.target.value));
  });
  modal.addEventListener('cancel', (event) => {
    event.preventDefault();
    closePanel();
  });
  modal.addEventListener('click', (event) => {
    if (event.target !== modal) return;
    const r = modal.getBoundingClientRect();
    if (
      event.clientX < r.left ||
      event.clientX > r.right ||
      event.clientY < r.top ||
      event.clientY > r.bottom
    )
      closePanel();
  });
  search.addEventListener('input', () => {
    if (search.value.trim()) {
      if (view !== 'search') {
        priorView = view;
        searchSource = 'library';
      }
      view = 'search';
    } else view = priorView;
    updateSearch(650);
    renderPage();
    content.scrollTop = 0;
  });
  search.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && providers.parse(search.value)) showImport(search.value.trim());
    else if (event.key === 'Escape') {
      navigate(priorView);
      search.blur();
    }
  });
  window.airsetFocusSearch = () => {
    if (panel) closePanel();
    search.focus();
    search.select();
  };
  window.airsetImportLink = (value) => showImport(typeof value === 'string' ? value : '');
  window.airsetBack = () => {
    if (panel) {
      closePanel();
      return true;
    }
    if (view !== 'discover') {
      navigate(view === 'search' ? priorView : 'discover');
      return true;
    }
    return false;
  };
  document.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      window.airsetFocusSearch();
    }
    if (
      event.code === 'Space' &&
      !event.repeat &&
      !event.target.closest('input,button,textarea,a,dialog,[contenteditable="true"]')
    ) {
      event.preventDefault();
      playPause();
    }
  });
  if ('mediaSession' in navigator) {
    const handlers = {
      play: requestPlay,
      pause: requestPause,
      previoustrack: previous,
      nexttrack: next,
      seekto: (e) => setPosition(e.seekTime),
    };
    for (const [name, handler] of Object.entries(handlers)) {
      try {
        navigator.mediaSession.setActionHandler(name, handler);
      } catch {}
    }
  }
  all('[data-icon]').forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
  all('.brand-mark').forEach((el) => (el.innerHTML = window.airsetMark));
  renderPage();
  syncPlayer();
  loadVimeoArtwork();
})();
