// Astral welcome voice. Browser/Telegram may require a user gesture for playback.
(() => {
  const KEY = 'astral-welcome-played';
  const audio = new Audio('https://v3b.fal.media/files/b/0ab5115a/Tg_DDJ4g1XZXHC6VMR_w2_output.mp3');
  audio.preload = 'none';
  audio.volume = 0.65;
  let started = false;
  const remove = () => {
    document.removeEventListener('pointerdown', attempt, true);
    document.removeEventListener('keydown', attempt, true);
  };
  function attempt() {
    if (started || sessionStorage.getItem(KEY) === '1') { remove(); return; }
    started = true;
    const play = audio.play();
    if (play && typeof play.then === 'function') {
      play.then(() => { sessionStorage.setItem(KEY, '1'); remove(); })
          .catch(() => { started = false; });
    } else { sessionStorage.setItem(KEY, '1'); remove(); }
  }
  if (sessionStorage.getItem(KEY) !== '1') {
    document.addEventListener('pointerdown', attempt, true);
    document.addEventListener('keydown', attempt, true);
    attempt(); // Autoplay is attempted, but often blocked by Telegram's webview.
  }
})();
