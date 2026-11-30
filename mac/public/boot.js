// Loading screen status lines: one at a time, crossfading, the first always the same and the rest in a fresh order.
(function () {
  const el = document.getElementById('boot-note');
  if (!el) return;
  const LINES = [
    // kept, and yours
    'Weighing the Tomatometer',
    'Turning spoilers to stone',
    'Treading the abyss',
    // serpent and gaze
    'Coiling the serpents',
    'Hissing at the end credits',
    'Shedding last night’s skin',
    'Meeting the gaze',
    'Counting the fangs',
    'Opening a hundred unblinking eyes',
    'Stirring the nest',
    'Tasting the air for fear',
    'Turning the curious to stone',
    'Untangling the coils',
    // horror cinema
    'Checking under the bed',
    'Locking the cabin door',
    'Ignoring the knock at the door',
    'Splitting up to search the house',
    'Answering the unknown caller',
    'Following the strange noise',
    'Playing the cursed tape',
    'Hearing footsteps upstairs',
    'Saying her name three times',
    'Lighting the last candle',
  ];
  for (let i = LINES.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [LINES[i], LINES[j]] = [LINES[j], LINES[i]]; }
  const order = ['Waking the serpents', ...LINES];
  let i = 0;
  el.textContent = order[0];
  const timer = setInterval(() => {
    if (!el.isConnected) { clearInterval(timer); return; }
    if (i >= order.length - 1) return;                 // stays on the last line if it ever runs out
    el.classList.add('swap');
    setTimeout(() => { i += 1; el.textContent = order[i]; el.classList.remove('swap'); }, 260);
  }, 1700);
})();
