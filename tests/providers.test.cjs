const test = require("node:test");
const assert = require("node:assert/strict");
const { existsSync } = require("node:fs");
const path = require("node:path");
global.window = { location: { origin: "https://org.airset.player" } };
global.document = { baseURI: "https://org.airset.player/index.html" };
require("../web/providers.js");
require("../web/catalog.js");
const { parse, watchUrl, embedUrl } = window.AirsetProviders;

test("shared and embedded video URLs resolve to the same recording", () => {
  const variants = [
    ["https://youtu.be/9oKl99PEbHw?t=7", "https://www.youtube.com/watch?v=9oKl99PEbHw"],
    ["https://music.youtube.com/watch?v=9oKl99PEbHw&si=123", "https://www.youtube.com/watch?v=9oKl99PEbHw"],
    ["vimeo.com/809938", "https://vimeo.com/809938"],
    ["https://player.vimeo.com/video/809938?h=abc123def4", "https://vimeo.com/809938/abc123def4"],
    ["https://www.dailymotion.com/video/x69cp1v_zazie", "https://www.dailymotion.com/video/x69cp1v"],
    ["https://dai.ly/x69cp1v", "https://www.dailymotion.com/video/x69cp1v"],
  ];
  for (const [input, expected] of variants) assert.equal(watchUrl(parse(input)), expected);
});

test("imports reject non-provider and malformed links", () => {
  for (const input of [
    "https://youtube.com.example/watch?v=9oKl99PEbHw",
    "https://youtube.com@other.example/watch?v=9oKl99PEbHw",
    "https://name:password@vimeo.com/809938",
    "https://vimeo.com:8443/809938",
    "https://www.youtube.com/playlist?list=sample",
    "https://vimeo.com/channels/",
    "https://dai.ly/",
    "file:///etc/passwd",
  ]) assert.equal(parse(input), null);
});

test("video switching preserves the playback offset and app origin", () => {
  const yt = new URL(embedUrl(parse("youtu.be/9oKl99PEbHw"), 12.8));
  assert.equal(yt.searchParams.get("origin"), window.location.origin);
  assert.equal(yt.searchParams.get("start"), "12");
  const vm = new URL(embedUrl(parse("vimeo.com/809938/abc123def4"), 19));
  assert.equal(vm.searchParams.get("h"), "abc123def4");
  assert.equal(vm.hash, "#t=19s");
});

test("every starter track has artwork, an independent audio stream and a video", () => {
  const videos = new Set();
  for (const track of window.AirsetCatalog) {
    assert.equal(track.fallbackArtwork, "art/" + track.genre.toLowerCase() + ".jpg");
    assert.ok(existsSync(path.resolve(__dirname, "../web", track.fallbackArtwork)));
    if (track.provider === "youtube") {
      assert.equal(track.artwork, "https://i.ytimg.com/vi/" + track.id + "/hqdefault.jpg");
    } else if (track.provider === "dailymotion") {
      assert.equal(track.artwork, "https://www.dailymotion.com/thumbnail/video/" + track.id);
    } else {
      assert.equal(track.artwork, undefined); // Resolved from Vimeo's oEmbed response at runtime.
    }
    assert.equal(new URL(track.audioUrl).protocol, "https:");
    assert.ok(track.duration > 0);
    const video = watchUrl(track);
    assert.ok(!videos.has(video));
    videos.add(video);
    assert.equal(parse(video).id, track.id);
  }
  assert.deepEqual(new Set(window.AirsetCatalog.map(t => t.provider)), new Set(["youtube", "vimeo", "dailymotion"]));
});

test("switching away from video discards a late Dailymotion stream", async (t) => {
  let finishLookup;
  const pending = new Promise(resolve => { finishLookup = resolve; });
  const media = Object.assign(new EventTarget(), {
    src: "", setAttribute() {}, pause() {}, removeAttribute() {}, load() {},
  });
  const container = {
    children: [],
    replaceChildren(...nodes) { this.children = nodes; },
  };
  const original = global.document;
  global.document = { ...original, createElement: () => media };
  window.airsetResolveVideo = () => pending;
  t.after(() => { global.document = original; delete window.airsetResolveVideo; });

  const controller = window.AirsetProviders.mount(container, parse("dai.ly/x69cp1v"));
  await Promise.resolve();
  controller.destroy();
  finishLookup("https://example.com/expired-session.m3u8");
  await new Promise(resolve => setImmediate(resolve));

  assert.deepEqual(container.children, []);
  assert.equal(media.src, "");
});
