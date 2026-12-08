// Catalog identities are stable when a later build selects a different video for a song.
(() => {
  'use strict';
  const videoKey = (track) => track.provider + ':' + track.id;
  const key = (track) => track.songKey ? 'song:' + track.songKey : videoKey(track);
  const normalize = (value) => String(value || '').normalize('NFKD').toLowerCase()
    .replace(/[\u0300-\u036f]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const titleKey = (track) => JSON.stringify([normalize(track.artist), normalize(track.title)]);

  function readMatches(records) {
    if (!Array.isArray(records)) throw new Error('Invalid catalog');
    return records.map((row) => {
      if (!row || !['songKey', 'provider', 'id', 'title', 'artist'].every(
        (field) => typeof row[field] === 'string' && row[field].trim(),
      ) || !Number.isFinite(row.duration) || row.duration <= 0 || !Array.isArray(row.musicSegments) || !row.musicSegments.length ||
        !window.AirsetProviders.parse(window.AirsetProviders.watchUrl(row))) {
        throw new Error('Invalid catalog song');
      }
      let previous = 0;
      for (const range of row.musicSegments) {
        if (!Array.isArray(range) || range.length !== 2) throw new Error('Invalid music range');
        const [start, end] = range;
        if (!Number.isFinite(start) || !Number.isFinite(end) || start < previous ||
          end <= start || end > row.duration + 0.001) throw new Error('Invalid music range');
        previous = end;
      }
      // Remote records select a provider ID and time ranges. Stream resolution belongs to the host.
      const { songKey, provider, id, title, artist, duration, musicSegments } = row;
      const track = { songKey, provider, id, title, artist, duration, musicSegments };
      for (const field of ['genre', 'artwork', 'discogsUrl', 'hash']) {
        if (typeof row[field] === 'string') track[field] = row[field];
      }
      return track;
    });
  }

  function indexSongs(matches, starters, imports) {
    const tracks = new Map();
    const byVideo = new Map();
    const byTitle = new Map();
    for (const match of matches) {
      if (!tracks.has(key(match))) {
        tracks.set(key(match), match);
        byTitle.set(titleKey(match), match);
      }
      byVideo.set(videoKey(match), tracks.get(key(match)));
    }

    function register(track) {
      const winner = byVideo.get(videoKey(track)) || byTitle.get(titleKey(track)) || track;
      byVideo.set(videoKey(track), winner);
      tracks.set(key(winner), winner);
      return winner;
    }
    // Keep the starter mix in its original order even when a saved match supersedes a link.
    const catalog = [...new Set([...starters.map(register), ...tracks.values()])];
    imports.forEach(register);
    return { tracks, byVideo, catalog };
  }

  const length = (track) => track?.musicSegments?.length
    ? track.musicSegments.reduce((sum, [start, end]) => sum + end - start, 0)
    : track?.duration || 0;

  // The seek bar measures the song. Provider SDKs and HTML media measure the whole video.
  function sourceTime(track, elapsed) {
    const segments = track.musicSegments;
    let remaining = Math.max(0, elapsed);
    if (!segments?.length) return remaining;
    for (const [start, end] of segments) {
      if (remaining < end - start) return start + remaining;
      remaining -= end - start;
    }
    return segments[segments.length - 1][1];
  }

  function songTime(track, raw) {
    const segments = track.musicSegments;
    if (!segments?.length) return { elapsed: raw };
    let elapsed = 0;
    for (const [start, end] of segments) {
      if (raw < start) return { elapsed, seek: start };
      if (raw < end) return { elapsed: elapsed + raw - start, boundary: end };
      elapsed += end - start;
    }
    return { elapsed, ended: true };
  }

  window.AirsetSongs = Object.freeze({ key, videoKey, normalize, readMatches, indexSongs, length, sourceTime, songTime });
})();
