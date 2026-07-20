(() => {
  const canvas = document.querySelector('#challenge');
  const context = canvas.getContext('2d');
  const status = document.querySelector('#status');
  const meter = document.querySelector('#meter');
  const start = document.querySelector('#start');
  let round = null;
  let socket = null;
  let activeFrame = null;
  let acceptingSelection = false;
  let countdownFrame = null;

  function stopTimers() {
    cancelAnimationFrame(countdownFrame);
  }

  function releaseFrame() {
    activeFrame?.close();
    activeFrame = null;
  }

  function runCountdown(durationMs) {
    const deadline = performance.now() + durationMs;
    const tick = () => {
      const remaining = Math.max(0, deadline - performance.now());
      meter.style.width = `${(remaining / round.duration_ms) * 100}%`;
      if (remaining === 0) {
        acceptingSelection = false;
        canvas.classList.remove('selectable');
        status.textContent = 'Time expired.';
        start.disabled = false;
        start.textContent = 'Next round';
        return;
      }
      countdownFrame = requestAnimationFrame(tick);
    };
    tick();
  }

  async function showFrame(blob) {
    const bitmap = await createImageBitmap(blob);
    releaseFrame();
    activeFrame = bitmap;
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  }

  async function begin() {
    stopTimers();
    releaseFrame();
    context.clearRect(0, 0, canvas.width, canvas.height);
    acceptingSelection = false;
    canvas.classList.remove('selectable');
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
          await showFrame(event.data);
          return;
        }
        const message = JSON.parse(event.data);
        if (message.type === 'start') {
          status.textContent = 'Tap the answer card before time expires.';
          acceptingSelection = true;
          canvas.classList.add('selectable');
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

  async function selectAt(event) {
    if (!round || !acceptingSelection) return;
    const bounds = canvas.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width;
    const y = (event.clientY - bounds.top) / bounds.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;

    acceptingSelection = false;
    canvas.classList.remove('selectable');
    stopTimers();
    status.textContent = 'Locking answer…';
    const response = await fetch(`/api/rounds/${encodeURIComponent(round.round_id)}/answer`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Trivia-Client': 'web-v2' },
      body: JSON.stringify({ submission_token: round.submission_token, x, y }),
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
  canvas.addEventListener('pointerup', selectAt);
})();
