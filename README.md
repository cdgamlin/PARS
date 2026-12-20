# PARS: *Playlist Aggregator Refiner Scheme*

Parses multiple FREE online M3U playlists to generate a custom IPTV.m3u playlist

Generated IPTV.m3u channel list currently contains 4,659 FREE IPTV channels (rebuilt December 2026)
* Python3 used for aggregating M3U files found elsewhere on the net (see [source code](https://github.com/cdgamlin/PARS/tree/main/PARS))
* Sources are English-speaking country lists (AU, NZ, UK, US, CA, IE) plus free FAST services (Pluto TV, Samsung TV Plus, Roku, Tubi); see `PARS/sources.txt`
* Australian channels include the Adelaide free-to-air line-up; many UK/US/CA streams are geo-blocked from Australia
* Compilation procedure ensures any URL duplicated between M3U files only occurs once in the final file
* Channels are grouped by type only (eg: "Comedy", "Movies", "News", "Sports") — every country's Comedy channels share one "Comedy" group, with no country prefix. Channels whose source group names a place or service rather than a type go in "General"
* Channel names end with a "[DOMAIN:CC]" suffix like the original version (eg: "Seven [MJHZ:AU]", "BET x Tyler Perry Comedy [JMP2:US]") — a 4-letter code for the stream host's domain plus a 2-letter country code
* X-rated channels are filtered out by the parser, so the playlist is family-safe
* Tokenised stream URLs are also filtered out, so no upstream tokens are republished; Plex is excluded for this reason
* A dead source no longer breaks the run: it is reported and skipped
* Regenerate any time with `python3 PARS/PARS.py`
* IPTV.m3u generated playlist is at [https://cdgamlin.github.io/IPTV.m3u](https://cdgamlin.github.io/IPTV.m3u)
* Project home page: [https://github.com/cdgamlin/PARS](https://github.com/cdgamlin/PARS)
* Programme guide (EPG) for Kodi: `https://i.mjh.nz/au/Adelaide/epg.xml.gz`

# How to install in Kodi

You will need to install IPTV Simple Client, and then add the generated playlist to this client

IPTV Simple Client is a Kodi addon that allows you to stream live TV channels from online IPTV streams

If IPTV Simple client has already been installed, it needs uninstalling before reinstalling:

1. Launch Kodi
2. Click Add-ons
3. Click the add-on browser "opened box" icon
4. Click My add-ons
5. Click PVR clients
6. Click IPTV Simple Client
7. Click Uninstall
8. Click "Yes" (for Are you sure?)
9. Click "Yes" (for removing associated data)


The steps to install IPTV Simple Client with the channel list in Kodi are:

1. Launch Kodi
2. Click Add-ons
3. Click the add-on browser "opened box" icon
4. Click Install from repository
5. Click Kodi Add-on repository
6. Click PVR clients
7. Click IPTV Simple Client
8. Click Install
9. Wait until you see Add-on installed message
10. Click IPTV Simple Client
11. Click Configure
12. Click Add add-on configuration
13. Click M3U Play List URL
14. Enter "https://cdgamlin.github.io/IPTV.m3u" (without quotes)
15. Click OK (to close the Virtual Keyboard)
16. Click OK (to close the Configuration Page)
17. Go back to the Kodi homepage
18. Click the power options "on/off" icon
19. Click Exit
20. Re-launch Kodi
21. Click TV
22. Wait until you see the TV channels are loaded (can take a minute)

Once in "TV", the best way to find channels is to press left, click "Group", then choose the category you are interested in

Groups are by type only (Comedy, Movies, News, Sports, Kids, Documentary and so on, plus "General" for everything uncategorised), so pick the type you feel like watching. Note many UK/US/CA streams are geo-blocked from Australia; the Adelaide free-to-air channels are in "General" along with the other Australian line-up

Email: cdgamlin (ąţ) gmail (ɗδţ) com
