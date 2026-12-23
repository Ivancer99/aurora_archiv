#!/usr/bin/env python3
"""Webcam del cielo (all-sky) per l'app: controlla ogni 3 ore quali immagini sono raggiungibili e aggiornate.
Scrive cams.json. Con --discover elenca le immagini trovate nelle pagine dei vari osservatori (per aggiungerne di nuove)."""
import json, re, sys, time, urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
UA = {'User-Agent': 'MeteoApp/1.1 (+https://github.com/Ivancer99/meteo)'}

def get(u, n=None, t=30):
    r = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t)
    return r, (r.read(n) if n else r.read())

PAGES = ['https://aurora.unis.no/Data.html', 'https://kho.unis.no/', 'https://aurora.unis.no/', 'https://fox.phys.uit.no/ASC/BACC5.html', 'https://fox.phys.uit.no/ASC/',
         'https://allsky.gi.alaska.edu/', 'https://allsky.gi.alaska.edu/poker-flat', 'https://www.spaceweatherlive.com/en/auroral-activity/webcams.html',
         'https://aurorawatch.ca/', 'https://auroramax.phys.ucalgary.ca/recent/', 'https://www.sgo.fi/Data/Optical/latest_skyi.php',
         'https://www.irf.se/en/forskning/kago/firmamentkamera/', 'https://space.fmi.fi/image/realtime/SSA/RAF_SSA/raf_allskyimages.php',
         'https://aurorasnow.fmi.fi/public_service/suomi/start_page.html', 'https://auroraalert.otago.ac.nz/aurora', 'https://www.aurorawatch.lancs.ac.uk/']

def discover():
    for p in PAGES:
        try:
            r, b = get(p); t = b.decode('utf-8', 'replace')
            imgs = sorted(set(re.findall(r'(?:src|href|data-src)=["\']?([^"\' >]+\.(?:jpe?g|png|gif)(?:\?[^"\' >]*)?)', t, re.I)))
            pages = sorted(set(re.findall(r'href=["\']([^"\']+\.(?:html?|php))', t, re.I)))[:60]
            print(f'\n=== {p} ({len(b)} byte)\nIMG: ' + ' | '.join(imgs[:120]) + '\nPAG: ' + ' | '.join(pages))
        except Exception as e:
            print(f'\n=== {p} ERRORE {e}')

def context(u):
    r, b = get(u); t = b.decode('utf-8', 'replace')
    for m in re.finditer(r'https?://[^"\' <>]+\.(?:jpe?g|png)', t, re.I):
        if 'spaceweatherlive' in m.group(0) or 'google' in m.group(0): continue
        caps = re.findall(r'data-caption="([^"]+)"', t[max(0, m.start() - 3000):m.start()])
        tag = t[max(0, m.start() - 400):m.end() + 200].replace('\n', ' ')
        attrs = re.findall(r'data-[a-z-]+="[^"]{0,80}"', tag)
        print('CAM', m.group(0), '|', caps[-1] if caps else '?', '|', ' '.join(attrs)[:300])

if '--context' in sys.argv:
    context('https://www.spaceweatherlive.com/en/auroral-activity/webcams.html'); sys.exit(0)
if '--discover' in sys.argv:
    discover(); sys.exit(0)
