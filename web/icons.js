(() => {
  const paths = {
    discover: '<circle cx="12" cy="12" r="9"/><path d="m15.9 8.1-2.5 5.3-5.3 2.5 2.5-5.3z"/>',
    bookmark: '<path d="M6 4.5A1.5 1.5 0 0 1 7.5 3h9A1.5 1.5 0 0 1 18 4.5v16l-6-3.7-6 3.7z"/>',
    history: '<path d="M3.5 10a8.6 8.6 0 1 1 1.3 7.2M3 4.5V10h5.5M12 7v5l3.5 2"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.4"/><path d="m15.2 15.2 4.9 4.9"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    play: '<path d="M7 4.8a.65.65 0 0 1 1-.55l11.2 7.1a.8.8 0 0 1 0 1.3L8 19.75a.65.65 0 0 1-1-.55z" fill="currentColor" stroke="none"/>',
    pause: '<path d="M7 5h3v14H7zm7 0h3v14h-3z" fill="currentColor" stroke="none"/>',
    next: '<path d="m5.5 5.3 10 6.7-10 6.7z" fill="currentColor" stroke="none"/><path d="M17.7 5.5v13" stroke-width="2.4"/>',
    previous:
      '<path d="m18.5 5.3-10 6.7 10 6.7z" fill="currentColor" stroke="none"/><path d="M6.3 5.5v13" stroke-width="2.4"/>',
    video:
      '<rect x="2.6" y="4.7" width="18.8" height="14.6" rx="3"/><path d="m10 8.3 5.7 3.7-5.7 3.7z" fill="currentColor" stroke="none"/>',
    queue:
      '<path d="M4 6h16M4 11h11M4 16h7"/><path d="m15 14 6 3.5-6 3.5z" fill="currentColor" stroke="none"/>',
    arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
    chevron: '<path d="m9 5 7 7-7 7"/>',
    headphones:
      '<path d="M4 14v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="12" width="4.5" height="8" rx="2"/><rect x="16.5" y="12" width="4.5" height="8" rx="2"/>',
    external: '<path d="M10 5H5v14h14v-5M13 4h7v7M20 4l-9 9"/>',
    link: '<path d="m10 14 4-4m-5 2-2 2a3 3 0 0 0 4 4l3-3m1-3 2-2a3 3 0 0 0-4-4l-3 3"/>',
    disk: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.3"/><path d="M6 12a6 6 0 0 1 6-6m0 12a6 6 0 0 0 6-6"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',
    mix: '<path d="M3 9v6m4-10v14m5-17v20m5-17v14m4-10v6"/>',
    youtube:
      '<path fill="currentColor" stroke="none" d="M22 7.1a3 3 0 0 0-2-2.1C18.2 4.5 12 4.5 12 4.5S5.8 4.5 4 5a3 3 0 0 0-2 2.1 26 26 0 0 0 0 9.8A3 3 0 0 0 4 19c1.8.5 8 .5 8 .5s6.2 0 8-.5a3 3 0 0 0 2-2.1 26 26 0 0 0 0-9.8ZM10 15.6V8.4l6 3.6z"/>',
    vimeo:
      '<path fill="currentColor" stroke="none" d="M22 7q-.4 3.5-5.4 9.6-4.2 5-7.1 3.9-1.7-.7-2.7-5.6L5.4 9.3Q4.7 7 3 8.5l-1.4.9L.8 8.2l4-3Q8.5 2.2 10 5.1q.8 1.5 1.6 6 .8 4.6 1.9 4.6.8 0 2.1-2.1 1.6-2.5 1.6-3.7 0-2.2-3.2-1.4Q15 3.4 19.4 4 22.4 4.1 22 7Z"/>',
    dailymotion:
      '<path fill="currentColor" stroke="none" fill-rule="evenodd" d="M16.3 3.5 21 2.3v16.9l-4.6 1v-1.7a7.3 7.3 0 1 1-.1-11.4zm-4.4 6.1a3.7 3.7 0 1 0 0 7.4 3.7 3.7 0 1 0 0-7.4Z"/>',
  };
  window.airsetIcon = (name, filled = false) =>
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="' +
    (filled ? 'currentColor' : 'none') +
    '" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">' +
    (paths[name] || paths.disk) +
    '</svg>';
  window.airsetMark =
    '<svg aria-hidden="true" viewBox="0 0 41 32" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" transform="skewX(-9)"><path d="M3 15v3m7-9v15M17 3v26M24 6v20M31 10v12m7-9v6"/></svg>';
})();
