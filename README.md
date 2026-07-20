# Trivia Guard

Independent FastAPI reference implementation for a 12-second, image-rendered trivia challenge. Questions and answers are rasterized server-side and streamed as changing WebP frames over a WebSocket. The browser receives only pixels, opaque signed tokens, timing metadata, and a canvas to tap; it never receives answer identifiers or an answer-to-location map.

This raises the cost of bulk OCR; it does not make screenshots or vision-model attacks impossible. Production protection comes from the combined deadline, single-use server state, rate limits, per-round rendering variation, and behavioral risk response.

## Security properties

- Server-authoritative deadline begins when the WebSocket first claims the round.
- Each stream ticket can claim its round only once, before rendering begins.
- Redis Lua scripts atomically start and consume rounds across multiple workers.
- Every answer token and stream ticket is HMAC signed and bound to an HttpOnly session cookie.
- Submissions are single-use, including wrong and late answers.
- Same-origin checks protect HTTP and WebSocket entry points.
- Per-IP and per-session fixed-window limits protect round creation and submission.
- Frames use per-session glyph synthesis plus per-frame jitter, channel offsets, localized warping, crossing lines, complementary stroke gaps, glyph-local decoys, bounded occlusions, and temporal shimmer.
- Answer cards occupy a per-round shuffled server-owned layout. The client submits normalized canvas coordinates; the server privately resolves the selected card.
- Frames are delivered progressively and the browser retains only the current decoded frame for display.
- No question or answer text is sent in HTML, JSON, WebSocket metadata, or SVG.
- Redis failure causes startup failure in production rather than silently disabling replay protection.

## Run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Replace TRIVIA_APP_SECRET in .env and make sure Redis is running.
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000>.

For a single-process development demonstration without Redis, set `TRIVIA_STATE_BACKEND=memory`. Never use the memory backend with multiple workers or for production.

## Tests

```bash
pytest
```

When Tesseract is installed locally, evaluate generated samples without adding an OCR runtime dependency:

```bash
python scripts/evaluate_ocr.py --samples 20 --mode single
python scripts/evaluate_ocr.py --samples 20 --mode mean
```

The command reports exact-transcription rate and mean token recall. Use it as a regression signal, not as proof against other OCR or vision models.

On macOS, the included Apple Vision helper provides a second independent OCR target:

```bash
swiftc scripts/vision_ocr.swift -o /tmp/trivia-vision-ocr
/tmp/trivia-vision-ocr path/to/frame.png
```

## Production integration notes

Terminate TLS at a trusted reverse proxy, set `TRIVIA_COOKIE_SECURE=true`, and list exact HTTPS origins in `TRIVIA_ALLOWED_ORIGINS`. Trust `X-Forwarded-For` only when requests can arrive solely through your controlled proxy; otherwise remove that lookup or configure proxy trust at the edge.

The included `normal/elevated/high` timing result is deliberately simple. In a real deployment, do not reveal the risk label to clients. Feed it into a server-side policy using account history, connection concurrency, answer accuracy, network reputation, and privacy-reviewed interaction signals. Avoid permanent device fingerprinting.

The visual demo is not an accessible production challenge. Provide a functionally equivalent accessible path with its own abuse controls; do not merely expose the visual question as plaintext to every client.

## Main-quiz boundary

Trivia Guard should be used only for protected rendering and selection. The parent quiz remains authoritative for player eligibility, the 12-second timer, answer locking, scoring, and reveal. Integrate the coordinate-selection result server-to-server; do not expose the resolved choice identifier to the browser.
