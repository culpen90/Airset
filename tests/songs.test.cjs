const test = require('node:test');
const assert = require('node:assert/strict');
global.window = {};
require('../web/providers.js');
require('../web/songs.js');
const { key, indexSongs, readMatches, length, sourceTime, songTime } = window.AirsetSongs;
const match = { songKey: 'example-recording', provider: 'vimeo', id: '809938', artist: 'Artist',
  title: 'Song', duration: 58, musicSegments: [[4, 14], [25, 40], [41, 55]] };

test('legacy library links, bookmarks and duplicate reissues resolve to one winning recording', () => {
  const starter = { provider: 'youtube', id: '9oKl99PEbHw', title: 'Sóng', artist: 'Artist' };
  const manual = { provider: 'dailymotion', id: 'x69cp1v', title: 'Song', artist: 'ARTIST' };
  const other = { ...starter, id: 'usF08oGjF8g', title: 'Song (Live)' };
  const index = indexSongs([match, { ...match }], [starter, other], [manual]);
  assert.deepEqual(index.catalog, [match, other]);
  assert.equal(index.tracks.size, 2);
  assert.equal(index.byVideo.get('youtube:9oKl99PEbHw'), match);
  assert.equal(index.byVideo.get('dailymotion:x69cp1v'), match);
  assert.equal(index.tracks.get(key(match)), match);
});

test('untrusted catalog rows accept only public identifiers, metadata and ordered music ranges', () => {
  const [row] = readMatches([{ ...match, audioUrl: 'https://unexpected.example/', html: '<b>' }]);
  assert.deepEqual(row, match);
  for (const invalid of [
    null, {}, { ...match, id: 'https://invalid' }, { ...match, provider: 'other' },
    { ...match, duration: NaN }, { ...match, musicSegments: [] }, { ...match, musicSegments: '4:14' },
    { ...match, musicSegments: [[4, 14], [13, 14]] }, { ...match, musicSegments: [[4, 60]] },
    { ...match, musicSegments: [[4, 4]] },
  ]) assert.throws(() => readMatches([invalid]));
});

test('audio clock skips intros, interludes and outros and maps song seeks back to the video', () => {
  assert.equal(length(match), 39);
  for (const [elapsed, raw] of [[0, 4], [3, 7], [10, 25], [25, 41], [38, 54], [39, 55]]) {
    assert.equal(sourceTime(match, elapsed), raw);
    assert.equal(songTime(match, raw).elapsed, elapsed);
  }
  assert.deepEqual(songTime(match, 0), { elapsed: 0, seek: 4 });
  assert.deepEqual(songTime(match, 14), { elapsed: 10, seek: 25 });
  assert.deepEqual(songTime(match, 40.1), { elapsed: 25, seek: 41 });
  assert.deepEqual(songTime(match, 56), { elapsed: 39, ended: true });

  const original = { duration: 48 };
  assert.equal(length(original), 48);
  assert.equal(sourceTime(original, 30), 30);
  assert.deepEqual(songTime(original, 30), { elapsed: 30 });
});
