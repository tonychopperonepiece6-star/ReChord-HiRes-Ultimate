import asyncio
import os
import re
from urllib.parse import quote, unquote

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

APP_NAME = "ReChord Hi-Res Ultimate"
VERSION = "1.1.0"
IA_SEARCH = "https://archive.org/advancedsearch.php"
IA_METADATA = "https://archive.org/metadata/"
IA_DOWNLOAD = "https://archive.org/download/"
USER_AGENT = "ReChord-HiRes-Ultimate/1.1.0 (open-audio add-on)"
TIMEOUT = httpx.Timeout(15.0, connect=8.0)

app = FastAPI(title=APP_NAME, version=VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "HEAD", "OPTIONS"], allow_headers=["*"])


def is_open_licensed(metadata: dict) -> bool:
    fields = metadata.get("metadata") or {}
    rights = " ".join(str(fields.get(k, "")) for k in ("licenseurl", "rights", "license")).lower()
    return any(x in rights for x in ("creativecommons.org", "public domain", "publicdomain", "cc0", "creativecommons"))


def flac_files(metadata: dict) -> list[dict]:
    return [f for f in metadata.get("files", []) if (str(f.get("name", "")).lower().endswith(".flac") or "flac" in str(f.get("format", "")).lower()) and f.get("private") not in ("true", True)]


async def get_metadata(client: httpx.AsyncClient, identifier: str) -> dict | None:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,180}", identifier):
        return None
    try:
        response = await client.get(IA_METADATA + quote(identifier, safe=""))
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        return None


async def read_flac_info(client: httpx.AsyncClient, url: str) -> dict:
    try:
        response = await client.get(url, headers={"Range": "bytes=0-41"}, follow_redirects=True)
        data = response.content
        if len(data) < 42 or data[:4] != b"fLaC" or (data[4] & 0x7F) != 0:
            return {}
        packed = int.from_bytes(data[18:26], "big")
        rate = (packed >> 44) & 0xFFFFF
        channels = ((packed >> 41) & 0x7) + 1
        depth = ((packed >> 36) & 0x1F) + 1
        samples = packed & ((1 << 36) - 1)
        result = {"codec": "FLAC", "container": "FLAC", "format": "FLAC", "audioQuality": "LOSSLESS", "sampleRate": rate or None, "bitDepth": depth or None, "channels": channels}
        if rate and samples:
            result["duration"] = round(samples / rate)
        if rate and depth and (depth > 16 or rate > 48000):
            result["audioQuality"] = "HI_RES"
        return result
    except httpx.HTTPError:
        return {}


@app.get("/")
async def root():
    return {"name": APP_NAME, "version": VERSION, "status": "ok", "manifest": "/manifest.json", "health": "/health"}


@app.get("/health")
async def health():
    return {"status": "ok", "version": VERSION}


@app.get("/manifest.json")
async def manifest():
    return {
        "id": "app.rechord.hires.ultimate",
        "name": APP_NAME,
        "version": VERSION,
        "description": "Open-licensed FLAC discovery with verified stream metadata.",
        "resources": ["search", "stream"],
        "types": ["track"],
        "idPrefixes": ["iaflac:"],
        "allowDownloads": 1,
        "checkValidLossless": 1,
        "settings": [
            {"key": "quality", "type": "select", "default": "lossless", "options": [{"label": "Lossless", "value": "lossless"}, {"label": "High", "value": "high"}]},
            {"key": "maxResults", "type": "select", "default": "15", "options": [{"label": "10 results", "value": "10"}, {"label": "15 results", "value": "15"}, {"label": "25 results", "value": "25"}]}
        ]
    }


@app.get("/search")
async def search(q: str = Query(..., min_length=1, max_length=180), limit: int = Query(15, ge=1, le=25), provider: str | None = None, region: str | None = None):
    del provider, region
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        try:
            response = await client.get(IA_SEARCH, params={"q": f"mediatype:audio AND ({q})", "fl[]": ["identifier", "title", "creator"], "rows": min(limit * 3, 75), "page": 1, "output": "json"})
            response.raise_for_status()
            docs = response.json().get("response", {}).get("docs", [])
        except (httpx.HTTPError, ValueError):
            raise HTTPException(502, "Open audio catalog is temporarily unavailable")

        semaphore = asyncio.Semaphore(6)

        async def inspect(doc):
            async with semaphore:
                identifier = str(doc.get("identifier") or "")
                meta = await get_metadata(client, identifier)
                if not meta or not is_open_licensed(meta):
                    return None
                files = flac_files(meta)
                if not files:
                    return None
                selected = max(files, key=lambda f: int(f.get("size") or 0))
                filename = str(selected.get("name") or "")
                creator = doc.get("creator") or (meta.get("metadata") or {}).get("creator") or "Unknown artist"
                if isinstance(creator, list):
                    creator = ", ".join(map(str, creator[:3]))
                runtime = (meta.get("metadata") or {}).get("runtime")
                try:
                    duration = int(float(runtime))
                except (TypeError, ValueError):
                    duration = None
                return {"id": f"iaflac:{identifier}:{quote(filename, safe='')}", "title": str(doc.get("title") or identifier), "artist": str(creator), "album": "Internet Archive", "duration": duration, "artworkURL": f"https://archive.org/services/img/{quote(identifier, safe='')}", "format": "flac", "audioQuality": "LOSSLESS"}

        tracks = await asyncio.gather(*(inspect(doc) for doc in docs))
        return {"tracks": [t for t in tracks if t][:limit]}


@app.get("/stream/{track_id:path}")
async def stream(track_id: str, quality: str = Query("LOSSLESS")):
    del quality
    if not track_id.startswith("iaflac:"):
        raise HTTPException(400, "Unsupported track identifier")
    parts = track_id.split(":", 2)
    if len(parts) != 3:
        raise HTTPException(400, "Malformed track identifier")
    identifier, filename = parts[1], unquote(parts[2])
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,180}", identifier) or not filename.lower().endswith(".flac") or "/" in filename or "\\" in filename:
        raise HTTPException(400, "Invalid FLAC identifier")
    url = IA_DOWNLOAD + quote(identifier, safe="") + "/" + quote(filename, safe="")
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        meta = await get_metadata(client, identifier)
        if not meta or not is_open_licensed(meta) or not any(f.get("name") == filename for f in flac_files(meta)):
            raise HTTPException(404, "Open-licensed FLAC source not found")
        info = await read_flac_info(client, url)
        selected = next(f for f in flac_files(meta) if f.get("name") == filename)
        info.update({"url": url, "format": "flac", "quality": ("Hi-Res" if info.get("audioQuality") == "HI_RES" else "Lossless"), "codec": "flac", "container": "flac", "manifest": "none", "encrypted": False, "fileSize": int(selected.get("size") or 0) or None, "source": "Internet Archive"})
        return info
