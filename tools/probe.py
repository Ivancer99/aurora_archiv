#!/usr/bin/env python3
"""Diagnostica delle fonti (lanciata a mano dal workflow 'Diagnostica fonti')."""
import re, sys, json, urllib.request
from datetime import datetime, timedelta, timezone
UA = {'User-Agent': 'MeteoApp/1.1 (+https://github.com/Ivancer99/meteo)'}
def get(u, t=40):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t); return r.status, r.read().decode('utf-8', 'replace')
    except Exception as e: return 0, str(e)
now = datetime.now(timezone.utc)
def show(n, u, k=1500):
    st, t = get(u); print(f'\n=== {n} [{st}] {u}\n{t[:k]}')
cmd = sys.argv[1] if len(sys.argv) > 1 else 'all'
if cmd in ('swl', 'all'):
    st, t = get('https://www.spaceweatherlive.com/en/auroral-activity/webcams.html')
    for m in re.finditer(r'<a\b[^>]*>', t):
        tag = m.group(0); cap = re.search(r'data-caption="([^"]+)"', tag); href = re.search(r'href="([^"]+)"', tag)
        txt = re.sub(r'<[^>]+>', ' ', t[m.end():m.end() + 400]).split('\n')[0]
        if 'list-group-item' in tag or cap:
            print('SWL', (cap.group(1) if cap else re.sub(r'\s+', ' ', txt).strip()[:70]), '|', href.group(1) if href else '', '|', ('fancybox' if cap else 'link'))
if cmd in ('mag', 'all'):
    show('GIN capabilities', 'https://imag-data.bgs.ac.uk/GIN_V1/GINServices?Request=GetCapabilities&format=json', 3000)
    s = (now - timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ'); e = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    show('GIN LER', f'https://imag-data.bgs.ac.uk/GIN_V1/GINServices?Request=GetData&format=iaga2002&testObsys=0&observatoryIagaCode=LER&samplesPerDay=minute&dataStartDate={s}&dataDuration=0.1&publicationState=best-avail', 1200)
    show('GIN json LER', f'https://imag-data.bgs.ac.uk/GIN_V1/GINServices?Request=GetData&format=json&observatoryIagaCode=LER&samplesPerDay=minute&dataStartDate={s}&dataDuration=0.1&publicationState=best-avail', 1200)
    show('USGS osservatori', 'https://geomag.usgs.gov/ws/observatories/', 2500)
    show('USGS BOU', f'https://geomag.usgs.gov/ws/data/?id=CMO&starttime={s}&endtime={e}&elements=H,D,Z&sampling_period=60&format=json', 800)
    show('AWN siti', 'https://aurorawatch-api.lancs.ac.uk/0.2/project/awn.xml', 2500)
    show('AWN attività', 'https://aurorawatch-api.lancs.ac.uk/0.2/status/alerting-site-activity.xml', 1500)
    show('IMAGE realtime', 'https://space.fmi.fi/image/realtime/UT/', 2500)
    show('NRCan', 'https://geomag.nrcan.gc.ca/data-donnee/sd-en.php', 1200)
    show('TGO', 'https://flux.phys.uit.no/geomag.html', 1500)
