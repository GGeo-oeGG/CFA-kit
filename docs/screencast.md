# Screencast: captions and storyboard

Target: 2 minutes, 1920×1080, 30 fps. No voice-over — the captions carry the story, so
the video works muted (GitHub, LinkedIn, a recruiter skimming).

## Recording settings

- OBS: 1920×1080, 30 fps, CQP 20, mp4. Window capture for the browser, display capture
  for the terminal.
- Terminal: Git Bash (PowerShell 5.1 paints `docker` stderr red, which looks like a
  crash on camera), font 16+, window ~100×30.
- Browser: separate window, bookmarks bar hidden (`Ctrl+Shift+B`), zoom 110–125%.
- Windows: notifications off (`Win+A` → focus assist). Docker Desktop and PyCharm closed.
- Pre-warm `http://localhost:8081/dash/` before recording: the first Streamlit render is
  slow and would read as a freeze.

## Captions

Times are approximate; keep each caption on screen for at least 3 seconds and never
caption a still frame twice.

| # | In–out | Caption | On screen |
| --- | --- | --- | --- |
| 1 | 0:00–0:06 | CFA kit — an event-driven shop in nine containers | title card / `docker compose ps` |
| 2 | 0:06–0:16 | FastAPI backend · Next.js frontend · analytics worker + dashboard | `docker compose ps` |
| 3 | 0:16–0:26 | Two Postgres databases: analytics cannot read the shop's | architecture section of the README |
| 4 | 0:26–0:36 | The funnel is computed from raw events, not from a mock | dashboard, Funnel tab |
| 5 | 0:36–0:46 | 400 viewed → 293 added to cart → 240 ordered → 216 paid | same, numbers visible |
| 6 | 0:46–0:58 | A real purchase: add to cart, checkout, pay | storefront |
| 7 | 0:58–1:10 | One outbox row per event, committed with the state change | order confirmation, then `logs -f api` |
| 8 | 1:10–1:22 | RabbitMQ delivers it; the dead-letter queue stays empty | RabbitMQ UI, `events` and `events.dlq` |
| 9 | 1:22–1:36 | Replaying all 7,162 events reproduces the same revenue | `python -m app.rebuild` output |
| 10 | 1:36–1:50 | README: contracts, design decisions, and how to run it | README / repo page |

Optional end card (1:50–2:00): the repo URL, no caption.

## Commands that appear on camera

```bash
docker compose ps

# after the purchase, in a second terminal
docker compose logs -f --tail=20 api

# idempotency of the projections
docker compose exec -T analytics-worker python -m app.rebuild
```

`docker compose ps` hides the one-shot `migrate` container (it has exited), so the
count on screen is the nine long-running services.

## Post-production

- Caption style: Segoe UI Semibold 34 px at 1080p, white on a `rgba(0,0,0,.65)` strip,
  16 px padding, lower third, above the taskbar. Two lines maximum, ~50 characters each.
- Cut the seed: it takes ~10 minutes. If it must appear, show a 3-second time-lapse of
  `make seed` and caption "400 customers, 1,200 orders, 3 months of history".
- Speed up nothing else: the value is that everything is visibly real time.
- Export H.264 mp4, then a 10-second GIF of the funnel tab for the README.
