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
- Groups are by type only ("Comedy", "Movies", "News"), never by
  country: source labels ("AU https://...") are kept for the build
  report, but AU/UK/US Comedy all land in one "Comedy" group in
  Kodi's Group view. Synonyms from different sources (Sport/Sports,
  Documentaries/Documentary, Reality TV/Reality) are normalised to
  one name; channels whose source group names a place or service
  rather than a type (Adelaide, UK, Fast Tubi, Undefined) go to
  "General".
- X-rated channels and YouTube/Twitch page links (which IPTV Simple
  Client cannot play) are filtered out, so the public playlist stays
  safe to publish and load on a family TV. "Adult Swim" is not
  X-rated and is kept.
- Channel names carry the 2024 version's "[DOMAIN:CC]" suffix
  (e.g. "Bloomberg TV [AMGI:TV]"): a 4-char consonant compression
  of the stream host's domain plus a 2-letter country code. Title
  case is otherwise left as the source had it.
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

# Type-only group taxonomy. Keys are source group names lower-cased
# (after any country label prefix is stripped); values are the one
# group name used in the playlist. In the spirit of the 2024
# config's EDIT_GROUP_TITLES, but "General" replaces its "XYZ" dump
# and Movies/Series/Classic stay separate instead of "Cinematic".
GROUP_ALIASES = {
    # Place/service/uncategorised groups carry no type -> General.
    "adelaide": "General", "au": "General", "australia": "General",
    "canada": "General", "ireland": "General", "nz": "General",
    "uk": "General", "usa": "General", "fast tubi": "General",
    "new on pluto tv": "General", "other": "General",
    "undefined": "General", "general": "General",
    "action & drama": "Drama", "bingeable drama": "Drama",
    "romance": "Drama",
    "animals": "Documentary", "animals + nature": "Documentary",
    "animals & nature": "Documentary", "documentaries": "Documentary",
    "documentary": "Documentary", "documentary + science": "Documentary",
    "environment": "Documentary", "history + science": "Documentary",
    "nature": "Documentary",
    "nature, history & science": "Documentary", "science": "Documentary",
    "animated": "Animation",
    "anime": "Anime & Gaming", "gaming & tech": "Anime & Gaming",
    "art": "Lifestyle", "culture": "Lifestyle", "health": "Lifestyle",
    "lifestyle & pop culture": "Lifestyle", "travel": "Lifestyle",
    "auction": "Shopping", "shop": "Shopping",
    "auto & motorsports": "Sports", "motor sports": "Sports",
    "3x3 basketball": "Sports", "bowling": "Sports",
    "pro wrestling": "Sports", "sport": "Sports",
    "sports & outdoors": "Sports",
    "outdoor": "Outdoors",
    "card games": "Game Shows", "daytime + game shows": "Game Shows",
    "game show": "Game Shows",
    "daytime & talk shows": "Entertainment",
    "tv & entertainment": "Entertainment",
    "classic tv": "Classic", "western & classic tv": "Classic",
    "classic tv comedy": "Comedy",
    "competition reality": "Reality", "reality competition": "Reality",
    "reality tv": "Reality", "real life adventure": "Reality",
    "cooking": "Home & Food", "food & travel": "Home & Food",
    "home + food": "Home & Food", "home improvement": "Home & Food",
    "crime drama": "Crime", "true crime": "Crime",
    "educational": "Education",
    "en español": "Spanish", "latino": "Spanish",
    "faith & family": "Religious",
    "children-music": "Kids",
    "holiday": "Holiday", "merry christmas!": "Holiday",
    "season's greetings": "Holiday",
    "local news": "News", "news & opinion": "News",
    "news + opinion": "News", "world": "News",
    "music & ambient": "Music", "music videos": "Music",
    "relax": "Ambiance",
    "sci-fi & fantasy": "Sci-Fi", "sci-fi + fantasy": "Sci-Fi",
    "sci-fi & horror": "Sci-Fi",
    "tv series": "Series",
    "vod movies": "Movies", "film": "Movies", "cinematic": "Movies",
}
COUNTRY_PREFIX_RE = re.compile(
    r"^(AU|NZ|UK|US|CA|IE|EN|FAST)\s*-\s*", re.I)

# "[DOMAIN:CC]" title suffix, as in the 2024 version. Source labels
# that name a country, used when the stream host's TLD cannot: the
# old code treated ".tv" and ".nz" hosts as unknown (".nz" because
# i.mjh.nz hosts Australian channels too) and fell back to the
# channel's country. EN/FAST sources name no country -> "TV".
LABEL_COUNTRY = {"AU": "AU", "NZ": "NZ", "UK": "UK", "US": "US",
                 "CA": "CA", "IE": "IE"}
# Fallback from a source group naming a country (subset of the 2024
# config's COUNTRY_TO_SUBCONTINENT_AND_CODE, English sources only).
GROUP_COUNTRY = {
    "australia": "AU", "new zealand": "NZ", "uk": "UK",
    "united kingdom": "UK", "great britain": "UK", "usa": "US",
    "united states": "US", "canada": "CA", "ireland": "IE",
}
SUFFIX_RE = re.compile(r"\[[A-Z0-9]{4}:[A-Z]{2}\]\s*$")
# Stream proxy hosts whose TLD says nothing about the channel's
# country (jmp2.uk proxies Pluto/Samsung streams for every region),
# treated like the old ".nz" case: fall back to the source label.
PROXY_HOSTS = {"jmp2.uk"}


def _host(url):
    return url.split("/")[2].split(":")[0] if "://" in url else ""


def domain_code(url):
    """4-char domain code, 2024 algorithm: second-level host label,
    upper-cased, digits-only labels blanked, padded with 'ZYZ', then
    consonant-compressed (first char kept, vowels/hyphens dropped
    from the middle, last 4 of the padded string kept), cut to 4.
    e.g. amagi.tv -> AMGI, pluto.tv -> PLTO, an IP host -> ZZYZ."""
    parts = _host(url).split(".")
    label = parts[-2].upper() if len(parts) >= 2 else ""
    padded = ("" if label.isdigit() else label) + "ZYZ"
    kept = [c for i, c in enumerate(padded)
            if c not in "AEIOU-" or i == 0 or i == len(padded) - 4]
    return (padded[0] + "".join(kept[1:-4]) + padded[-4:])[:4]


def country_code(url, label="", group=""):
    """2-letter country code: host TLD, with the 2024 fallback for
    ".tv"/".nz" hosts to the channel's source country."""
    host = _host(url).lower()
    tld = host.split(".")[-1].upper()
    code = tld if len(tld) == 2 and tld.isalpha() else "TV"
    if any(host == p or host.endswith("." + p) for p in PROXY_HOSTS):
        code = "TV"  # proxy TLD, not the channel's country
    if code in ("TV", "NZ"):
        code = (LABEL_COUNTRY.get((label or "").upper())
                or GROUP_COUNTRY.get((group or "").strip().lower())
                or "TV")
    return code


def add_title_suffix(title, url, label="", group=""):
    """Append ' [DOMAIN:CC]' unless the title already ends with one."""
    if SUFFIX_RE.search(title):
        return title
    return f"{title} [{domain_code(url)}:{country_code(url, label, group)}]"


def normalize_group(group):
    """Map a source group name to a type-only group name."""
    name = COUNTRY_PREFIX_RE.sub("", (group or "").strip())
    name = re.sub(r"\s*\([A-Za-z]{2}\)\s*$", "", name).strip()
    name = re.sub(r"\s+", " ", name)
    if not name:
        return "General"
    alias = GROUP_ALIASES.get(name.lower())
    if alias:
        return alias
    # Unknown type: keep it, tidied ("Home + Food" style -> "&").
    return name.replace(" + ", " & ")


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
            # Type-only groups: the source label (AU/UK/FAST...) is
            # deliberately not prefixed, so e.g. every country's
            # Comedy channels share one "Comedy" group.
            raw_group = group
            group = normalize_group(group)
            yield {
                "title": add_title_suffix(title, line, label, raw_group),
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
