#!/usr/bin/env python3
"""PARS: Playlist Aggregator Refiner Scheme (fixed version).

Aggregates free, publicly listed M3U playlists into one IPTV.m3u.

Fixes over the 2024 version:
- A dead source no longer kills the run: each source is fetched with a
  timeout, failures are reported and skipped, and the run only fails
  if *every* source fails.
- #EXTVLCOPT / #EXTHTTP lines between #EXTINF and the stream URL are
  kept (they carry the user-agent / referrer some streams need)
  instead of silently dropping those channels.
- Channels with no tvg-logo no longer crash the write step.
- tvg-id is preserved, so an EPG can match channels.
- Attribute parsing handles commas inside quoted values and titles
  containing commas.
- Sources can carry a label ("AU https://...") used to prefix the
  group, so Kodi's Group view browses by country then category.
- X-rated channels and YouTube/Twitch page links (which IPTV Simple
  Client cannot play) are filtered out, so the public playlist stays
  safe to publish and load on a family TV. "Adult Swim" is not
  X-rated and is kept.
"""
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
# Group names that mark a channel as X-rated, plus known adult brands.
ADULT_GROUP_RE = re.compile(r"\b(adult|xxx|erotic|porn|18\+)\b", re.I)
ADULT_TITLE_RE = re.compile(
    r"\b(playboy|hustler|brazzers|penthouse|dorcel|babestation|"
    r"vivid tv|redlight|erox{1,3}|private tv|visit-x|jasmin tv|"
    r"erotic|porn|xxx)\b", re.I)
UNPLAYABLE_HOSTS = ("youtube.com", "youtu.be", "twitch.tv")


def exclusion_reason(title, group, url):
    """'nsfw', 'unplayable', 'token', or None if the channel is kept."""
    low = url.lower()
    if "x-plex-token" in low or re.search(r"[?&]token=", low):
        return "token"  # never republish upstream tokenised stream URLs
    if any(host in low for host in UNPLAYABLE_HOSTS):
        return "unplayable"
    # "Adult Swim" (cartoons) and "adult contemporary" music are fine,
    # whether they appear in the title or the group name.
    clean_group = re.sub(r"adult (swim|contemporary)", "", group, flags=re.I)
    if ADULT_GROUP_RE.search(clean_group):
        return "nsfw"
    cleaned = re.sub(r"adult (swim|contemporary)", "", title, flags=re.I)
    if ADULT_TITLE_RE.search(cleaned):
        return "nsfw"
    return None


def is_excluded(title, group, url):
    """True for X-rated channels and links Kodi cannot play directly."""
    return exclusion_reason(title, group, url) is not None


def parse_extinf(line):
    """Split an #EXTINF line into (attrs dict, title)."""
    # Title starts at the first comma outside quotes.
    in_quotes = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            head, title = line[:i], line[i + 1:].strip()
            break
    else:
        head, title = line, ""
    return dict(ATTR_RE.findall(head)), title


def parse_playlist(text, label="", stats=None):
    """Yield channel dicts from M3U text."""
    pending = None  # (attrs, title, option lines)
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            attrs, title = parse_extinf(line)
            pending = (attrs, title, [])
        elif line.startswith(("#EXTVLCOPT:", "#EXTHTTP:")) and pending:
            pending[2].append(line)
        elif line.startswith("#"):
            continue
        elif pending and line.startswith(("http://", "https://")):
            attrs, title, options = pending
            pending = None
            if not title:
                continue
            if stats is not None:
                stats["raw"] = stats.get("raw", 0) + 1
            group = (attrs.get("group-title") or "General").split(";")[0].strip() or "General"
            reason = exclusion_reason(title, group, line)
            if reason:
                if stats is not None:
                    stats[reason] = stats.get(reason, 0) + 1
                continue
            if label:
                group = f"{label} - {group}"
            yield {
                "title": title,
                "url": line,
                "tvg-id": attrs.get("tvg-id", ""),
                "tvg-logo": attrs.get("tvg-logo", ""),
                "group-title": group,
                "options": options,
            }
        else:
            pending = None


def fetch(url, user_agent, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def read_sources(path):
    """Each non-comment line is '[LABEL ]URL'."""
    sources = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and not parts[0].startswith("http"):
            label, url = parts
        else:
            label, url = "", line
        sources.append((label, url))
    return sources


def aggregate(sources, user_agent, fetcher=fetch):
    """Fetch and merge sources. Returns (channels, report lines)."""
    by_url = {}
    report = []
    ok = 0
    totals = {"raw": 0, "nsfw": 0, "unplayable": 0, "token": 0,
              "kept_before_dedupe": 0}
    for label, url in sources:
        try:
            text = fetcher(url, user_agent)
        except Exception as exc:  # dead source: report and keep going
            report.append(f"SKIPPED {label} {url}: {exc}")
            continue
        stats = {}
        found = list(parse_playlist(text, label, stats))
        for key in totals:
            if key != "kept_before_dedupe":
                totals[key] += stats.get(key, 0)
        totals["kept_before_dedupe"] += len(found)
        if not found:
            report.append(f"SKIPPED {label} {url}: no channels parsed")
            continue
        ok += 1
        report.append(
            f"OK      {label} {url}: raw={stats.get('raw', 0)} "
            f"kept={len(found)} nsfw_filtered={stats.get('nsfw', 0)} "
            f"unplayable_filtered={stats.get('unplayable', 0)} "
            f"token_filtered={stats.get('token', 0)}")
        for ch in found:
            existing = by_url.get(ch["url"])
            if existing is None:
                by_url[ch["url"]] = ch
            else:  # merge any metadata the first copy lacked
                for key in ("tvg-id", "tvg-logo"):
                    if not existing[key] and ch[key]:
                        existing[key] = ch[key]
                if not existing["options"] and ch["options"]:
                    existing["options"] = ch["options"]
    if ok == 0:
        raise RuntimeError("every source failed; not writing an empty playlist")
    channels = sorted(by_url.values(),
                        key=lambda c: (c["group-title"].lower(), c["title"].lower()))
    totals["duplicates_removed"] = totals["kept_before_dedupe"] - len(channels)
    totals["final"] = len(channels)
    report.append(
        f"TOTALS  raw={totals['raw']} nsfw_filtered={totals['nsfw']} "
        f"unplayable_filtered={totals['unplayable']} "
        f"token_filtered={totals['token']} "
        f"kept_before_dedupe={totals['kept_before_dedupe']} "
        f"duplicates_removed={totals['duplicates_removed']} "
        f"final={totals['final']}")
    return channels, report


EPG_URLS = ("https://i.mjh.nz/au/Adelaide/epg.xml.gz,"
            "https://i.mjh.nz/nz/epg.xml.gz")


def render(channels):
    lines = [f'#EXTM3U x-tvg-url="{EPG_URLS}"']
    for n, ch in enumerate(channels, 1):
        attrs = f'tvg-chno="{n}" group-title="{ch["group-title"]}"'
        if ch["tvg-id"]:
            attrs += f' tvg-id="{ch["tvg-id"]}"'
        if ch["tvg-logo"]:
            attrs += f' tvg-logo="{ch["tvg-logo"]}"'
        lines.append(f"#EXTINF:-1 {attrs},{ch['title']}")
        lines.extend(ch["options"])
        lines.append(ch["url"])
        lines.append("")
    return "\n".join(lines)


def main():
    config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    sources = read_sources(HERE / config.get("INPUT_FILE", "sources.txt"))
    channels, report = aggregate(sources, config["USER_AGENT"])
    out = HERE.parent / config.get("OUTPUT_FILE", "IPTV.m3u")
    out.write_text(render(channels), encoding="utf-8")
    print("\n".join(report))
    print(f"Wrote {len(channels)} channels to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
