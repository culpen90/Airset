// URL normalization, public metadata and official video player controls.
(() => {
  'use strict';

  const names = Object.freeze({ youtube: 'YouTube', vimeo: 'Vimeo', dailymotion: 'Dailymotion' });
  const ytId = /^[\w-]{11}$/;
  const vimeoId = /^[1-9]\d{0,11}$/;
  const dmId = /^x[a-z0-9]{2,13}$/i;
  const privateHash = /^[a-zA-Z0-9]{6,32}$/;
  const sdkLoads = new Map();

  function parse(input) {
    if (typeof input !== 'string' || input.length > 4096) return null;
    let raw = input.trim();
    if (!raw || /[\s\\]/.test(raw)) return null;
    if (!/^[a-z][\w+.-]*:/i.test(raw)) raw = 'https://' + raw;
    let url;
    try {
      url = new URL(raw);
    } catch {
      return null;
    }
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.port) return null;

    const host = url.hostname.toLowerCase().replace(/^www\./, '');
    const path = url.pathname.split('/').filter(Boolean);
    if (host === 'youtu.be' && path.length === 1 && ytId.test(path[0])) {
      return { provider: 'youtube', id: path[0] };
    }
    if (['youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtube-nocookie.com'].includes(host)) {
      const id =
        path[0] === 'watch'
          ? url.searchParams.get('v')
          : ['shorts', 'live', 'v', 'embed'].includes(path[0])
            ? path[1]
            : '';
      return id && ytId.test(id) ? { provider: 'youtube', id } : null;
    }
    if (host === 'vimeo.com' || host === 'player.vimeo.com') {
      const match = url.pathname.match(
        /^\/(?:video\/|channels\/[^/]+\/|groups\/[^/]+\/videos\/|(?:album|showcase)\/\d+\/video\/)?(\d+)(?:\/([a-zA-Z0-9]+))?\/?$/,
      );
      if (!match || !vimeoId.test(match[1])) return null;
      const hash = match[2] || url.searchParams.get('h');
      if (hash && !privateHash.test(hash)) return null;
      return hash ? { provider: 'vimeo', id: match[1], hash } : { provider: 'vimeo', id: match[1] };
    }
    let dm;
    if (host === 'dai.ly' && path.length === 1) dm = path[0];
    if (host === 'dailymotion.com' || host === 'm.dailymotion.com') {
      if (path[0] === 'video') dm = path[1];
      if (path[0] === 'embed' && path[1] === 'video') dm = path[2];
    }
    if (host === 'geo.dailymotion.com' && /^\/player(?:\/\w+)?\.html$/.test(url.pathname)) {
      dm = url.searchParams.get('video');
    }
    const id = dm?.split('_')[0];
    return id && dmId.test(id) ? { provider: 'dailymotion', id: id.toLowerCase() } : null;
  }

  function watchUrl(track) {
    const { provider, id, hash } = track;
    if (provider === 'youtube' && ytId.test(id)) return 'https://www.youtube.com/watch?v=' + id;
    if (provider === 'vimeo' && vimeoId.test(id) && (!hash || privateHash.test(hash))) {
      return 'https://vimeo.com/' + id + (hash ? '/' + hash : '');
    }
    if (provider === 'dailymotion' && dmId.test(id)) return 'https://www.dailymotion.com/video/' + id;
    throw new Error('Choose a valid YouTube, Vimeo or Dailymotion video link.');
  }

  async function publicJSON(url, signal) {
    const controller = new AbortController();
    const abort = () => controller.abort();
    const deadline = setTimeout(abort, 7500);
    if (signal?.aborted) abort();
    signal?.addEventListener('abort', abort, { once: true });
    try {
      const response = await fetch(url, { signal: controller.signal, credentials: 'omit' });
      if (!response.ok) throw new Error('The music service could not return details right now.');
      return await response.json();
    } finally {
      clearTimeout(deadline);
      signal?.removeEventListener('abort', abort);
    }
  }

  const dmFields = 'id,title,owner.screenname,duration,thumbnail_480_url,allow_embed';
  function formatMetadata(data, provider) {
    const title = String(data.title || '').trim();
    if (!title) throw new Error('Video details are unavailable.');
    const thumbnail = data.thumbnail_url || data.thumbnail_480_url || '';
    return {
      title,
      artist: String(data.author_name || data['owner.screenname'] || names[provider]),
      artwork: /^https:\/\//i.test(thumbnail) ? thumbnail : '',
      duration: Math.max(0, Number(data.duration) || 0),
    };
  }

  async function metadata(track) {
    const watch = watchUrl(track);
    const dm = track.provider === 'dailymotion';
    const url = dm
      ? 'https://api.dailymotion.com/video/' + track.id + '?fields=' + dmFields
      : (track.provider === 'vimeo'
          ? 'https://vimeo.com/api/oembed.json'
          : 'https://www.youtube.com/oembed') +
        '?url=' +
        encodeURIComponent(watch);
    return formatMetadata(await publicJSON(url), track.provider);
  }

  async function searchDailymotion(query, { signal } = {}) {
    const text = String(query || '')
      .trim()
      .slice(0, 160);
    if (!text) return [];
    const params = new URLSearchParams({
      channel: 'music',
      search: text,
      sort: 'relevance',
      flags: 'no_live',
      limit: '10',
      fields: dmFields,
    });
    const data = await publicJSON('https://api.dailymotion.com/videos?' + params, signal);
    return (data.list || [])
      .filter((item) => dmId.test(item.id) && item.allow_embed && item.title)
      .map((item) => ({
        provider: 'dailymotion',
        id: item.id,
        genre: 'Music',
        ...formatMetadata(item, 'dailymotion'),
      }));
  }

  function embedUrl(track, startTime = 0) {
    watchUrl(track);
    let url;
    const start = Math.max(0, Math.floor(Number(startTime) || 0));
    if (track.provider === 'youtube') {
      url = new URL('https://www.youtube.com/embed/' + track.id);
      url.search = new URLSearchParams({
        enablejsapi: '1',
        playsinline: '1',
        autoplay: '1',
        start: String(start),
      });
      // WKWebView hosts the interface using loadHTMLString with the app's HTTPS base URL.
      const origin = [window.airsetAppOrigin, window.location?.origin, document.baseURI].find(
        (value) => typeof value === 'string' && /^https?:\/\//i.test(value),
      );
      if (origin) url.searchParams.set('origin', new URL(origin).origin);
    } else if (track.provider === 'vimeo') {
      url = new URL('https://player.vimeo.com/video/' + track.id);
      if (track.hash) url.searchParams.set('h', track.hash);
      url.searchParams.set('autoplay', '1');
      url.searchParams.set('playsinline', '1');
      url.searchParams.set('dnt', '1');
      if (start) url.hash = 't=' + start + 's';
    } else {
      // Public Dailymotion watch pages own their player configuration.
      return null;
    }
    return url.href;
  }

  function loadSDK(provider) {
    const api = () => (provider === 'youtube' ? window.YT?.Player : window.Vimeo?.Player);
    if (api()) return Promise.resolve(api());
    if (sdkLoads.has(provider)) return sdkLoads.get(provider);
    const request = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.async = true;
      const deadline = setTimeout(failed, 12000);
      function failed() {
        clearTimeout(deadline);
        script.remove();
        sdkLoads.delete(provider);
        reject(new Error('The video controls could not connect.'));
      }
      function ready() {
        if (!api()) return;
        clearTimeout(deadline);
        resolve(api());
      }
      if (provider === 'youtube') {
        window.onYouTubeIframeAPIReady = ready;
        script.src = 'https://www.youtube.com/iframe_api';
      } else {
        script.src = 'https://player.vimeo.com/api/player.js';
        script.onload = ready;
      }
      script.onerror = failed;
      document.head.append(script);
    });
    sdkLoads.set(provider, request);
    return request;
  }

  // Dailymotion provides a public watch page even when a video has no embeddable player ID.
  function mountDailymotion(container, track, options) {
    const source = watchUrl(track);
    const media = document.createElement('video');
    media.controls = true;
    media.playsInline = true;
    media.preload = 'metadata';
    media.setAttribute('aria-label', track.title || 'Dailymotion video');
    let active = true;
    let wantsPlay = true;
    let pendingTime = Math.max(0, Number(options.startTime) || 0);

    function fallback() {
      if (!active) return;
      active = false;
      media.pause();
      media.removeAttribute('src');
      media.load();
      const link = document.createElement('a');
      link.href = source;
      link.target = '_blank';
      link.rel = 'noopener';
      link.className = 'provider-link';
      link.textContent = 'Open Dailymotion player';
      container.classList.add('source-page');
      container.replaceChildren(link);
      options.onError?.('The video is available through the Dailymotion player.');
    }
    function play() {
      wantsPlay = true;
      if (active && media.currentSrc)
        media.play().catch(() => {
          if (active) options.onState?.('paused');
        });
    }
    function seek(seconds) {
      if (!active || !Number.isFinite(seconds) || seconds < 0) return;
      pendingTime = seconds;
      if (media.readyState)
        media.currentTime = Number.isFinite(media.duration) ? Math.min(seconds, media.duration) : seconds;
    }
    media.addEventListener('loadedmetadata', () => {
      if (!active) return;
      if (pendingTime) seek(pendingTime);
      options.onState?.('ready');
      if (wantsPlay) play();
    });
    media.addEventListener('playing', () => {
      if (active) options.onState?.('playing');
    });
    media.addEventListener('pause', () => {
      if (active && !media.ended) options.onState?.('paused');
    });
    media.addEventListener('timeupdate', () => {
      if (active) options.onTime?.(media.currentTime);
    });
    media.addEventListener('ended', () => {
      if (active) options.onEnded?.();
    });
    media.addEventListener('error', fallback);
    container.replaceChildren(media);
    Promise.resolve()
      .then(async () => {
        if (!window.airsetResolveVideo) throw new Error();
        const url = new URL(await window.airsetResolveVideo(source));
        if (url.protocol !== 'https:' || url.username || url.password) throw new Error();
        if (active) media.src = url.href;
      })
      .catch(fallback);
    return {
      play,
      seek,
      pause() {
        wantsPlay = false;
        media.pause();
      },
      destroy() {
        active = false;
        media.pause();
        media.removeAttribute('src');
        media.load();
        container.replaceChildren();
      },
    };
  }

  function mount(container, track, options = {}) {
    const { onState, onTime, onEnded, onError } = options;
    if (track.provider === 'dailymotion') return mountDailymotion(container, track, options);
    const youtube = track.provider === 'youtube';
    let active = true;
    let ready = false;
    let player = null;
    let clock;
    let readinessTimeout;
    let start = Math.max(0, Number(options.startTime) || 0);
    let wantsPlay = true;
    const frame = document.createElement('iframe');

    function report(state) {
      if (!active) return;
      onState?.(state);
      if (state === 'ended') onEnded?.();
    }
    function failed(message) {
      clearTimeout(readinessTimeout);
      if (active) onError?.(message);
    }
    function seek(seconds) {
      if (!Number.isFinite(seconds) || seconds < 0) return;
      start = seconds;
      if (!ready) return;
      if (youtube) player.seekTo(seconds, true);
      else player.setCurrentTime(seconds).catch(() => {});
    }
    function play() {
      wantsPlay = true;
      if (!ready) return;
      if (youtube) player.playVideo();
      else player.play().catch(() => report('paused'));
    }
    function pause() {
      wantsPlay = false;
      if (!ready) return;
      if (youtube) player.pauseVideo();
      else player.pause().catch(() => {});
    }
    function didReady() {
      if (!active) return;
      clearTimeout(readinessTimeout);
      ready = true;
      report('ready');
      if (start) seek(start);
      if (wantsPlay) play();
      else pause();
    }
    function destroy() {
      active = false;
      clearInterval(clock);
      clearTimeout(readinessTimeout);
      if (player) {
        const cleanup = player.destroy();
        if (cleanup?.catch) cleanup.catch(() => {});
      }
      frame.remove();
    }

    frame.src = embedUrl(track, start);
    frame.title = (track.title || names[track.provider]) + ' video player';
    frame.allow = 'autoplay; fullscreen; picture-in-picture; encrypted-media; web-share';
    frame.allowFullscreen = true;
    frame.referrerPolicy = 'strict-origin-when-cross-origin';
    frame.width = '100%';
    frame.height = '100%';
    frame.style.border = '0';
    container.replaceChildren(frame);

    readinessTimeout = setTimeout(() => {
      failed(names[track.provider] + ' did not connect. Open the video on its source to try there.');
    }, 18000);
    loadSDK(track.provider)
      .then((Player) => {
        if (!active) return;
        if (youtube) {
          player = new Player(frame, {
            events: {
              onReady: didReady,
              onStateChange(event) {
                const state = { 0: 'ended', 1: 'playing', 2: 'paused' }[event.data];
                if (state) report(state);
              },
              onAutoplayBlocked() {
                report('paused');
              },
              onError(event) {
                const message = [101, 150].includes(event.data)
                  ? 'The owner only allows this video on YouTube.'
                  : event.data === 100
                    ? 'This YouTube video is private or unavailable.'
                    : 'YouTube could not play this video here.';
                failed(message);
              },
            },
          });
          clock = setInterval(() => {
            if (active && ready && player.getPlayerState() === 1) onTime?.(player.getCurrentTime());
          }, 500);
        } else {
          player = new Player(frame);
          player.on('play', () => report('playing'));
          player.on('pause', () => report('paused'));
          player.on('ended', () => report('ended'));
          player.on('timeupdate', (data) => {
            if (active) onTime?.(data.seconds);
          });
          player.on('error', () => failed('Vimeo could not play this video here.'));
          player
            .ready()
            .then(didReady)
            .catch(() => failed('Vimeo could not open this video.'));
        }
      })
      .catch((error) => failed(error.message));
    return { play, pause, seek, destroy };
  }

  window.AirsetProviders = Object.freeze({
    names,
    parse,
    watchUrl,
    embedUrl,
    metadata,
    searchDailymotion,
    mount,
  });
})();
