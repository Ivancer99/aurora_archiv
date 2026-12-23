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

# nome, lat, lon, immagine, pagina del gestore
CAMS = [
    ['Svalbard · Kjell Henriksen Obs.', 78.148, 16.043, 'https://kho.unis.no/Quicklooks/kho_sony.jpg', 'https://kho.unis.no/'],
    ['Capo Nord', 71.17, 25.78, 'https://live-image.panomax.com/cams/5067/recent_reduced.jpg', 'https://www.panomax.com/'],
    ['Tromsø / Skibotn (UiT)', 69.35, 20.36, 'https://fox.phys.uit.no/ASC/Latest_ASC01.png', 'https://fox.phys.uit.no/ASC/'],
    ['Setermoen (Troms)', 68.86, 18.35, 'https://www.yr.no/webcams/1/2000/setermoen/3.jpg', 'https://www.yr.no/'],
    ['Loen (Vestland)', 61.87, 6.85, 'https://live-image.panomax.com/cams/1941/recent_reduced.jpg', 'https://www.panomax.com/'],
    ['Brekke (Vestland)', 61.0, 5.3, 'https://www.yr.no/webcams/1/2000/ortneset/1.jpg', 'https://www.yr.no/'],
    ['Kiruna (IRF)', 67.84, 20.41, 'https://www.irf.se/alis/allsky/krn/latest_medium.jpeg', 'https://www.irf.se/en/forskning/kago/firmamentkamera/'],
    ['Abisko (SGO)', 68.36, 18.82, 'https://www.sgo.fi/Data/Optical/iXon/ABK_latest.jpg', 'https://www.sgo.fi/Data/RealTime/allinone.php'],
    ['Porjus nord', 66.96, 19.82, 'https://uk.jokkmokk.jp/photo/nr4/latest.jpg', 'https://uk.jokkmokk.jp/'],
    ['Porjus ovest', 66.95, 19.80, 'https://uk.jokkmokk.jp/photo/nr3/latest.jpg', 'https://uk.jokkmokk.jp/'],
    ['Kevo (FMI)', 69.76, 27.01, 'https://aurorasnow.fmi.fi/public_service/images/latest_KEV.jpg', 'https://aurorasnow.fmi.fi/'],
    ['Kilpisjärvi (FMI)', 69.05, 20.79, 'https://aurorasnow.fmi.fi/public_service/images/latest_KIL.jpg', 'https://aurorasnow.fmi.fi/'],
    ['Sodankylä (SGO)', 67.37, 26.63, 'https://www.sgo.fi/Data/RealTime/Kuvat/skyi_SOD_latest.jpg', 'https://www.sgo.fi/Data/RealTime/allinone.php'],
    ['Sodankylä colori (UCL)', 67.42, 26.39, 'https://www.sgo.fi/Data/RealTime/Kuvat/UCL.jpg', 'https://www.sgo.fi/Data/RealTime/allinone.php'],
    ['Oulu (SGO)', 65.06, 25.47, 'https://www.sgo.fi/pub_asc/requests/skyi_test/skyi_OUL_latest.jpg', 'https://www.sgo.fi/Data/Optical/latest_skyi.php'],
    ['Syrjävaara, Kaavi', 63.0, 28.3, 'https://www.syrjavaara.fi/img/syrjavaara_latest_img.jpg', 'https://www.syrjavaara.fi/'],
    ['Nyrölä (Sirius)', 62.34, 25.51, 'https://aurorasnow.fmi.fi/public_service/images/latest_SIR.jpg', 'https://aurorasnow.fmi.fi/'],
    ['Nyrölä cielo intero', 62.36, 25.53, 'https://aurorasnow.fmi.fi/public_service/images/latest_SIR_AllSky.jpg', 'https://aurorasnow.fmi.fi/'],
    ['Metsähovi, Kirkkonummi', 60.22, 24.39, 'https://aurorasnow.fmi.fi/public_service/images/latest_HOV.jpg', 'https://aurorasnow.fmi.fi/'],
    ['Helsinki (FMI)', 60.20, 24.96, 'https://space.fmi.fi/MIRACLE/RWC/latest_HEL.jpg', 'https://space.fmi.fi/'],
    ['San Pietroburgo', 59.94, 30.31, 'https://starvisor.ru/wp-content/uploads/webcam/cap_spbd.jpg', 'https://starvisor.ru/'],
    ['Kaliningrad', 54.71, 20.51, 'https://starvisor.ru/wp-content/uploads/webcam/cap_klnsky.jpg', 'https://starvisor.ru/'],
    ['Strezhevoy (Siberia)', 60.73, 77.60, 'https://starvisor.ru/wp-content/uploads/webcam/capture_str.jpg', 'https://starvisor.ru/'],
    ['Ettelsberg (Germania)', 51.27, 8.58, 'https://www.foto-webcam.eu/webcam/ettelsberg/current/1920.jpg', 'https://www.foto-webcam.eu/webcam/ettelsberg/'],
    ['Yellowknife (AuroraMAX)', 62.45, -114.37, 'https://auroramax.phys.ucalgary.ca/recent/recent_480p.jpg', 'https://www.asc-csa.gc.ca/eng/astronomy/auroramax/'],
    ['Isle Royale (Michigan)', 48.0, -88.9, 'https://www.nps.gov/webcams-isro/northshore.jpg', 'https://www.nps.gov/isro/learn/photosmultimedia/webcams.htm'],
    ['Hope (New Jersey)', 40.91, -74.97, 'https://www.allskycam.com/u/627/latest_full.jpg', 'https://www.allskycam.com/'],
    ['Mayhill (New Mexico)', 32.90, -105.47, 'https://allsky.linuxkidd.com/image-fullsize.jpg', 'https://allsky.linuxkidd.com/'],
    ['Craigie (Australia Occ.)', -31.79, 115.77, 'https://www.allskycam.com/u/606/latest_full.jpg', 'https://www.allskycam.com/'],
    ['Sydney', -33.87, 151.21, 'https://admin.meteobridge.com/cam/9c25cda08544cf0db24b350b27d1e5f5/camplus.jpg', 'https://www.meteobridge.com/'],
]

def check():
    now = datetime.now(timezone.utc); out = []
    for name, lat, lon, url, link in CAMS:
        c = {'name': name, 'lat': lat, 'lon': lon, 'url': url, 'link': link, 'checked': now.strftime('%Y-%m-%dT%H:%M')}
        try:
            r, b = get(url, t=40)
            lm = r.headers.get('Last-Modified')
            c.update(ok=len(b) > 5000, bytes=len(b))
            if lm:
                d = parsedate_to_datetime(lm); c['lm'] = d.strftime('%Y-%m-%dT%H:%M'); c['age_h'] = round((now - d).total_seconds() / 3600, 1)
        except Exception as e:
            msg = str(e)
            # irraggiungibile dai server di GitHub (es. solo IPv6): dal telefono può funzionare
            c.update(ok=None if 'unreachable' in msg or 'Name or service' in msg else False, err=msg[:120])
        out.append(c); print(('OK ' if c.get('ok') else '?? ' if c.get('ok') is None else 'NO ') + name, c.get('bytes'), c.get('age_h'), c.get('err', ''))
    json.dump({'updated': now.strftime('%Y-%m-%dT%H:%M'), 'cams': out}, open(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('-') else 'cams.json', 'w'), indent=1, ensure_ascii=False)

if "--context" in sys.argv:
    context('https://www.spaceweatherlive.com/en/auroral-activity/webcams.html'); sys.exit(0)
if '--discover' in sys.argv:
    discover(); sys.exit(0)

check()
