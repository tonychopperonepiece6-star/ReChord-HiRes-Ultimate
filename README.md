# ReChord Hi-Res Ultimate

A hosted HTTP music add-on for ReChord / BitChord-compatible clients. It searches the Internet Archive for **explicitly open-licensed FLAC files**, then reports codec, sample rate, bit depth and channels parsed from the FLAC STREAMINFO block.

## What it does

- Searches open-licensed Internet Archive audio items.
- Returns only items with a FLAC file and an explicit Creative Commons / public-domain rights marker.
- Streams the original FLAC file URL; no transcoding or artificial upscaling.
- Reports measured sample rate, bit depth and channel count when the FLAC header is available.
- Supports lossless-first source ordering and ReChord's normal source fallback.
- Exposes the BitChord add-on routes: `/manifest.json`, `/search?q=...`, and `/stream/{id}`.

## Important limitations

- This is an open-catalog FLAC add-on, **not** a Qobuz/Tidal account integration.
- Search results depend on Internet Archive metadata and its availability.
- A file is only advertised when its metadata contains an explicit open-license/public-domain signal. This conservative filter can omit files whose license metadata is missing.
- The stream URL points to the original Archive FLAC. Network availability and actual playback still depend on the upstream host and the ReChord player.
- Hi-Res is reported only when the FLAC STREAMINFO header reports more than 16 bits or more than 48 kHz. The original file is never upgraded.
- The add-on does not bypass subscriptions, DRM, or provider restrictions.

## Deploy on Render

1. Push this branch to GitHub.
2. In Render, choose **New → Blueprint**, connect this repository, and select `render.yaml`.
3. Wait for the web service to become Live.
4. Open `https://YOUR-SERVICE.onrender.com/health`; it should return JSON with `"status":"ok"`.
5. Open `https://YOUR-SERVICE.onrender.com/manifest.json` and confirm the add-on manifest loads.

You can also deploy the included `Dockerfile` to another Docker-compatible host. The service listens on the `PORT` environment variable (default 8000).

## Add to ReChord

In ReChord, open **Settings → Sources → Add an addon** and paste the deployed root URL, for example:

`https://YOUR-SERVICE.onrender.com`

The manifest is also available at `/manifest.json`. Enable the add-on and place it above YouTube Music if you want it tried first. ReChord will continue to the next source when the add-on has no match or cannot be reached.

## Local development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

Quick checks:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/manifest.json
curl --get --data-urlencode "q=Beethoven" http://localhost:8000/search
```

## API contract

- `GET /manifest.json`: declares `search` and `stream`, download support, and lossless-output gating.
- `GET /search?q={query}`: returns `{"tracks":[...]}` with stable `iaflac:` IDs.
- `GET /stream/{id}?quality=LOSSLESS`: returns an absolute FLAC URL plus codec/container/manifest/encryption and measured technical metadata.

CORS is enabled for HTTP clients. The manifest intentionally does not enable BitChord-only attestation, because this is intended for the ReChord fork as well.

## License

This add-on is distributed under the GNU GPL-3.0-or-later. It is independent of Internet Archive and the music rights holders. Users must follow the rights and terms attached to each item.
