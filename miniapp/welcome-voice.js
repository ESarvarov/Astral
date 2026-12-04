// Play as soon as the Mini App is ready, or at the first user gesture if autoplay is blocked.
(() => {
  const audio = document.getElementById('welcome-voice');
  audio.volume = 0.65;
  let playing = false;

  async function attempt() {
    if (playing) return;
    playing = true;
    try {
      await audio.play();
      document.removeEventListener('click', attempt, true);
      document.removeEventListener('keydown', attempt, true);
    } catch {
      playing = false;
    }
  }

  document.addEventListener('click', attempt, true);
  document.addEventListener('keydown', attempt, true);
  void attempt();
})();
