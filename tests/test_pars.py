import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "PARS"))
from PARS import aggregate, normalize_group, parse_playlist, render

SAMPLE = """#EXTM3U x-tvg-url="https://example.com/guide.xml"
#EXTINF:-1 tvg-id="ABCNews.au@Sydney" tvg-logo="https://i.imgur.com/x.png" group-title="News",ABC News (Australia) (720p)
https://example.com/abc.m3u8
#EXTINF:-1 tvg-id="Duna.hu@SD" group-title="General",Duna, World
#EXTVLCOPT:http-user-agent=Mozilla/5.0
http://example.com/duna.m3u8
#EXTINF:-1 group-title="Kids;Animation",No Logo Channel
https://example.com/nologo.m3u8
#EXTINF:-1 group-title="News",Duplicate Stream
https://example.com/abc.m3u8
"""


def test_parse_keeps_vlcopt_and_tvg_id():
    chans = list(parse_playlist(SAMPLE, "AU"))
    assert len(chans) == 4
    duna = chans[1]
    assert duna["title"] == "Duna, World"          # comma in title kept
    assert duna["options"] == ["#EXTVLCOPT:http-user-agent=Mozilla/5.0"]
    assert chans[0]["tvg-id"] == "ABCNews.au@Sydney"
    assert chans[0]["group-title"] == "News"  # type only, no label prefix
    assert chans[1]["group-title"] == "General"
    assert chans[2]["group-title"] == "Kids"
    assert chans[2]["tvg-logo"] == ""              # missing logo is fine


def test_dead_source_is_skipped_not_fatal():
    def fetcher(url, ua):
        if "dead" in url:
            raise OSError("404")
        return SAMPLE
    chans, report = aggregate([("AU", "https://ok"), ("XX", "https://dead")],
                              "ua", fetcher=fetcher)
    assert len(chans) == 3          # duplicate URL merged
    assert any(r.startswith("SKIPPED XX") for r in report)


def test_render_roundtrip():
    chans = list(parse_playlist(SAMPLE, "AU"))
    out = render(chans)
    assert out.startswith("#EXTM3U")
    assert 'tvg-id="ABCNews.au@Sydney"' in out
    assert "#EXTVLCOPT:http-user-agent=Mozilla/5.0" in out
    assert len(list(parse_playlist(out))) == 4


def test_x_rated_and_unplayable_filtered_adult_swim_kept():
    text = """#EXTM3U
#EXTINF:-1 group-title="XXX",Playboy TV
https://example.com/playboy.m3u8
#EXTINF:-1 group-title="Adult",Some Channel
https://example.com/adult.m3u8
#EXTINF:-1 group-title="Kids",Adult Swim
https://example.com/swim.m3u8
#EXTINF:-1 group-title="News",YouTube Channel
https://www.youtube.com/watch?v=abc
"""
    titles = [c["title"] for c in parse_playlist(text, "AU")]
    assert titles == ["Adult Swim"]


def test_nsfw_names_filtered_pop_adult_kept_and_stats_counted():
    text = """#EXTM3U
#EXTINF:-1 group-title="General",EroXXX
https://example.com/ero.m3u8
#EXTINF:-1 group-title="General",Private TV HD
https://example.com/private.m3u8
#EXTINF:-1 group-title="General",Visit-X TV
https://example.com/visitx.m3u8
#EXTINF:-1 group-title="Music",Stingray Pop Adult
https://example.com/pop.m3u8
#EXTINF:-1 group-title="Movies",Token Channel
https://example.com/movie.m3u8?X-Plex-Token=secret
#EXTINF:-1 group-title="Movies",Generic Token Channel
https://example.com/movie2.m3u8?token=secret
"""
    stats = {}
    titles = [c["title"] for c in parse_playlist(text, "AU", stats)]
    assert titles == ["Stingray Pop Adult"]
    assert stats == {"raw": 6, "nsfw": 3, "token": 2}


def test_groups_are_type_only_and_synonyms_merged():
    # Clint's example: every country's Comedy is just "Comedy".
    assert normalize_group("AU - Comedy") == "Comedy"
    assert normalize_group("UK - Comedy") == "Comedy"
    assert normalize_group("US - Comedy") == "Comedy"
    assert normalize_group("Comedy") == "Comedy"
    # Synonyms from different sources collapse to one group.
    assert normalize_group("UK - Sport") == "Sports"
    assert normalize_group("FAST - Sports") == "Sports"
    assert normalize_group("UK - Documentaries") == "Documentary"
    assert normalize_group("US - Reality TV") == "Reality"
    assert normalize_group("EN - VOD Movies (EN)") == "Movies"
    assert normalize_group("US - Local News") == "News"
    # Place/service/uncategorised groups have no type -> General.
    assert normalize_group("AU - Adelaide") == "General"
    assert normalize_group("FAST - Fast Tubi") == "General"
    assert normalize_group("US - Undefined") == "General"
    assert normalize_group("") == "General"
    # Label argument no longer prefixes groups when parsing.
    text = """#EXTM3U
#EXTINF:-1 group-title="Comedy",Funny Channel
https://example.com/funny.m3u8
"""
    chans = list(parse_playlist(text, "UK"))
    assert chans[0]["group-title"] == "Comedy"
