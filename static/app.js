(() => {
  const canvas = document.querySelector('#challenge');
  const context = canvas.getContext('2d');
  const status = document.querySelector('#status');
  const meter = document.querySelector('#meter');
  const start = document.querySelector('#start');
  const answerButtons = [...document.querySelectorAll('[data-choice]')];
  let round = null;
  let socket = null;
  let frames = [];
  let frameTimer = null;
  let countdownFrame = null;

  const enableAnswers = (enabled) => answerButtons.forEach((button) => { button.disabled = !enabled; });

  function stopTimers() {
    clearInterval(frameTimer);
    cancelAnimationFrame(countdownFrame);
  }

  function drawFrames(interval) {
    let index = 0;
    clearInterval(frameTimer);
    frameTimer = setInterval(() => {
      if (!frames.length) return;
      const image = frames[index % frames.length];
      context.drawImage(image, 0, 0, canvas.width, canvas.height);
      index += 1;
    }, interval);
  }

  function runCountdown(durationMs) {
    const deadline = performance.now() + durationMs;
    const tick = () => {
      const remaining = Math.max(0, deadline - performance.now());
      meter.style.width = `${(remaining / round.duration_ms) * 100}%`;
      if (remaining === 0) {
        enableAnswers(false);
        status.textContent = 'Time expired.';
        return;
      }
      countdownFrame = requestAnimationFrame(tick);
    };
    tick();
  }

  async function addFrame(blob) {
    const bitmap = await createImageBitmap(blob);
    frames.push(bitmap);
    if (frames.length === 1) context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  }

  async function begin() {
    stopTimers();
    frames.forEach((frame) => frame.close());
    frames = [];
    enableAnswers(false);
    start.disabled = true;
    canvas.style.display = 'block';
    status.textContent = 'Preparing secure round…';
    try {
      const response = await fetch('/api/rounds', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
      if (!response.ok) throw new Error((await response.json()).detail || 'Could not create round');
      round = await response.json();
      const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
      socket = new WebSocket(`${scheme}://${location.host}/ws/rounds/${encodeURIComponent(round.round_id)}`);
      socket.binaryType = 'blob';
      socket.onopen = () => socket.send(JSON.stringify({ ticket: round.websocket_ticket }));
      socket.onmessage = async (event) => {
        if (event.data instanceof Blob) {
          await addFrame(event.data);
          return;
        }
        const message = JSON.parse(event.data);
        if (message.type === 'start') {
          status.textContent = 'Choose A, B, C, or D.';
          enableAnswers(true);
          drawFrames(message.frame_interval_ms);
          runCountdown(message.duration_ms);
        }
      };
      socket.onerror = () => { status.textContent = 'The secure stream could not be opened.'; };
      socket.onclose = (event) => {
        if (event.code === 1008) status.textContent = 'This round expired or was rejected.';
      };
    } catch (error) {
      status.textContent = error.message;
      start.disabled = false;
    }
  }

  async function answer(choice) {
    enableAnswers(false);
    stopTimers();
    status.textContent = 'Checking answer…';
    const response = await fetch(`/api/rounds/${encodeURIComponent(round.round_id)}/answer`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Trivia-Client': 'web-v1' },
      body: JSON.stringify({ submission_token: round.submission_token, choice_index: choice }),
    });
    const result = await response.json();
    status.textContent = response.ok
      ? `${result.correct ? 'Correct' : 'Not quite'} · ${(result.elapsed_ms / 1000).toFixed(2)}s`
      : result.detail;
    start.disabled = false;
    start.textContent = 'Next round';
    socket?.close();
  }

  start.addEventListener('click', begin);
  answerButtons.forEach((button) => button.addEventListener('click', () => answer(Number(button.dataset.choice))));
})();
