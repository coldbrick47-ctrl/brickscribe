# Brickscribe

**Turn any YouTube video into a clean transcript.**

Paste a YouTube link. Brickscribe gets the video's title and captions, shows the
transcript, and lets you copy it or download it as a `.txt` file. Every
transcript is saved in a local library, so you can read it again without
internet.

Free and open: no account, no API key, no paid service.

---

## What it does

- Paste a YouTube link (`youtube.com/watch`, `youtu.be`, Shorts, Live, embed) or
  a bare video ID.
- Shows the video title, channel, thumbnail, language, caption type, length,
  and word count.
- Shows the transcript. Use the **Timestamps** switch to show or hide
  timestamps. In timestamp view, tap a timestamp to open the video at that
  moment.
- **Copy** puts the transcript on your clipboard.
- **Download .txt** saves the transcript as a text file (with or without
  timestamps, following the switch). On a computer, the browser saves the file
  directly. On iPhone and Android, the button opens the phone's share sheet with
  the `.txt` file attached (choose **Save to Files** on iPhone). The share sheet
  is used because the browser inside some apps ignores download links.
- **Saved transcripts**: every transcript you fetch is kept in a local library.
  Tap an item to read it again. Delete it with the bin icon.

---

## Run it on your computer (local steps)

Brickscribe is one small Python app. It serves the web page and the API on
port `3001`. It needs Python 3.10 or newer.

### macOS or Linux

```bash
cd brickscribe
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn server.app:app --host 127.0.0.1 --port 3001
```

### Windows (PowerShell)

```powershell
cd brickscribe
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn server.app:app --host 127.0.0.1 --port 3001
```

Then open <http://localhost:3001> in your browser.

To use it from an iPhone on the same Wi-Fi network, start the server with
`--host 0.0.0.0`, find your computer's local IP address, and open
`http://<computer-ip>:3001` on the phone.

To stop the server, press `Ctrl+C` in the terminal.

### Requirements

- Python 3.10+
- `fastapi`, `uvicorn`, `youtube-transcript-api`, `yt-dlp` (installed by
  `requirements.txt`)
- Internet access for fetching captions from YouTube

No environment variables or keys are needed.

---

## Host it permanently (Render, free tier)

The project includes a `render.yaml` file with the build and start commands.
Render runs the app on a public HTTPS address.

1. Put this project in a GitHub repository.
2. Sign up at <https://render.com> and connect your GitHub account.
3. In Render, choose **New > Blueprint**, pick the repository, and apply.
   (Or choose **New > Web Service**, set build command
   `pip install -r requirements.txt` and start command
   `uvicorn server.app:app --host 0.0.0.0 --port $PORT`, and pick the Free
   plan.)
4. Open the HTTPS address Render gives you, for example
   `https://brickscribe.onrender.com`, in Safari on the iPhone.

Render notes, honestly:

- The free plan sleeps after 15 minutes with no visitors. The next visit takes
  about a minute to wake the app. A paid instance stays awake all the time.
- On the free plan the disk is temporary. Saved transcripts in the library are
  lost when the app restarts or redeploys. Downloaded `.txt` files stay on the
  device. To keep the library on the server, add a persistent disk on a paid
  Render instance and set `BRICKSCRIBE_DATA_DIR` to the disk's mount path.
- YouTube blocks captions from most data-center addresses like Render's.
  When the direct fetch is blocked, Brickscribe asks the free
  [TranscribeYouTube](https://transcribeyoutube.com/) service (no key, fetches
  from a home connection), then tries `yt-dlp`. That service allows 5 requests
  a minute, 30 an hour and 100 a day per address. It sends the video link to
  that service. If every path fails, Brickscribe says so plainly.
- Open the permanent address in Safari, not inside another app's browser, so
  downloads and the share sheet work normally.

---

## Offline mode: what "offline" means here

YouTube captions come from YouTube, so **fetching a new transcript needs
internet**.

"Saving transcripts locally" means the app stores them in a SQLite file on the
machine that runs it:

```
data/brickscribe.db
```

When the app is running locally, saved transcripts are read from that file.
They open and stay readable with no internet connection. If you try to fetch a
new video while offline, Brickscribe says clearly that it cannot reach YouTube
and points you to your saved transcripts. It does not pretend that YouTube
fetching works offline.

Set `BRICKSCRIBE_DATA_DIR=/some/folder` to keep the database in another folder.

---

## How it works

```
Browser (phone-first web app)
        |
        v
FastAPI server  (server/app.py)  on port 3001
   |         |            |
   |         |            +--> Local SQLite library (server/store.py, data/brickscribe.db)
   |         +--> Captions (server/captions.py)
   |                1. youtube-transcript-api: reads YouTube's public caption tracks
   |                2. TranscribeYouTube free API: fallback when YouTube blocks the server
   |                3. yt-dlp subtitle download: last fallback
   +--> Title and channel (server/youtube.py): YouTube oEmbed endpoint (free, no key)
```

Project layout:

```
server/
  app.py        HTTP API, error handling, serves the web folder
  captions.py   Caption fetching and VTT parsing (primary + fallback)
  youtube.py    YouTube link parsing, oEmbed metadata
  store.py      SQLite library (save, list, get, delete)
  errors.py     Shared error type with friendly messages
web/
  index.html    App page
  styles.css    Styles (no external fonts or assets)
  app.js        App logic (vanilla JS, no build step)
  favicon.svg
requirements.txt
README.md
```

The frontend is plain HTML, CSS, and JavaScript. There is no Node build step.

### Caption choices

- Brickscribe prefers English captions: written captions first, then
  auto-generated captions. If the video has no English captions, it uses the
  original language track.
- Auto-generated captions often repeat the previous line. Exact back-to-back
  repeats are removed.
- The first fallback asks [TranscribeYouTube](https://transcribeyoutube.com/),
  a free hosted API with no key. It fetches captions from a home connection,
  so it works when YouTube blocks the server (Render, for example). Limits per
  address: 5 requests a minute, 30 an hour, 100 a day. The video link is sent
  to that service. The service is independent and not part of this project.
- The last fallback downloads English subtitles with `yt-dlp`. It is only used
  when the earlier paths are blocked or fail. It tries the `android_vr` player
  client first, because YouTube often asks cloud IPs for a sign-in with the
  default client, then falls back to the default client.
- If every path fails, Brickscribe says so plainly and keeps your saved
  transcripts usable.

### API

| Method   | Path                        | What it does                                         |
| -------- | --------------------------- | ---------------------------------------------------- |
| `POST`   | `/api/transcripts`          | Body `{"url": "..."}`. Fetch from YouTube and save.   |
| `GET`    | `/api/transcripts`          | List saved transcripts (from local storage).          |
| `GET`    | `/api/transcripts/{id}`     | Get one saved transcript (from local storage).        |
| `GET`    | `/api/transcripts/{id}/download?timestamps=1` | Download the transcript as a `.txt` file attachment. |
| `DELETE` | `/api/transcripts/{id}`     | Delete a saved transcript.                            |
| `GET`    | `/api/health`               | Health check.                                         |

Errors use a stable shape:

```json
{ "error": { "code": "no_captions", "message": "..." } }
```

Codes: `invalid_url`, `no_captions`, `video_unavailable`, `offline`,
`blocked`, `rate_limited`, `service_unavailable`, `fetch_failed`, `not_found`,
`invalid_request`, `internal_error`.

---

## Honest limits

- **A video must have captions.** Videos with captions turned off cannot be
  turned into a transcript.
- **YouTube can block requests.** YouTube blocks caption requests from most
  servers, including Render. Brickscribe then asks the free TranscribeYouTube
  service (no key, limited per address), then tries `yt-dlp`. If every path
  fails, it says so and asks you to try again later. There is no paid API or
  key in this project.
- **No translation.** Brickscribe returns captions in English when available,
  otherwise in the video's original caption language. It does not translate.
- **No speech-to-text.** It reads captions. It does not listen to audio.
- **Title, channel, and thumbnail need internet** when first fetched. Saved
  transcripts keep the copy of those details that was saved with them.
- **Local library is per machine.** Transcripts saved in the cloud preview are
  in that preview's `data/` folder. Transcripts saved on your own computer are
  in that computer's `data/` folder. Use **Download .txt** to move them.
- **Not a public multi-user service.** There is no login and no access control.
  Run it for yourself, or on a trusted network.

---

## Troubleshooting

- **"Cannot reach YouTube"**: check the internet connection. Fetching needs
  internet.
- **"The free transcript service is over its limit for now"**: the free
  fallback service allows 5 requests a minute, 30 an hour and 100 a day per
  address. Wait for the time shown in the message, then try again.
- **"The free transcript service is busy or down right now"** or **"The app
  could not reach the free transcript service"**: the free fallback service is
  having a problem. Wait a few minutes, then try again. Saved transcripts still
  work.
- **"YouTube blocked the caption request"**: YouTube blocked the direct fetch,
  and the `yt-dlp` backup was blocked too. Wait a minute and try again, or try
  another video.
- **"This video does not have captions"**: pick a video that has subtitles.
- **Port 3001 is already in use**: stop the other program, or use
  `--port 3002` and open `http://localhost:3002`.
- **Copy did not work on an older browser**: select the transcript text by hand
  and copy it. Modern browsers on iPhone and desktop use the normal clipboard
  button.
