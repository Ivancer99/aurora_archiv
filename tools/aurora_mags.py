#!/usr/bin/env python3
"""Magnetometri di tutto il mondo per il radar aurora dell'app Meteo.

Ogni 20 minuti (workflow mags.yml) scarica l'ultima ora e mezza di dati di:
  - INTERMAGNET tramite il servizio GIN del British Geological Survey (circa 150 osservatori);
  - USGS (osservatori USA, in tempo reale);
  - rete IMAGE / MIRACLE dell'Istituto meteorologico finlandese (Finlandia, Svalbard, Polonia, Baltici);
  - rete AuroraWatch UK (Lancaster).
Per ogni stazione calcola quanto si è mosso il campo magnetico orizzontale nell'ultima ora (escursione H, nT)
e la variazione più rapida (dH/dt, nT/min): sono le misure a terra che accompagnano l'aurora.
Scrive mags.json (pubblicato sul ramo "live", senza storico).
"""
import json, math, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

UA = {'User-Agent': 'MeteoApp/1.1 (+https://github.com/Ivancer99/meteo)'}
NOW = datetime.now(timezone.utc)
OUT = sys.argv[1] if len(sys.argv) > 1 else 'mags.json'
GIN = 'https://imag-data.bgs.ac.uk/GIN_V1/GINServices?'


def get(u, t=40):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t) as r:
        return r.read().decode('utf-8', 'replace')


def maglat(lat, lon):
    pl, pn = math.radians(80.8), math.radians(-72.6)
    a, b = math.radians(lat), math.radians(lon)
    return math.degrees(math.asin(math.sin(a) * math.sin(pl) + math.cos(a) * math.cos(pl) * math.cos(b - pn)))


def pdt(s):
    s = s.replace(' ', 'T').replace('Z', '')[:19]
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def summarize(st, times, H):
    """times: datetime, H: componente orizzontale (nT). Ultimi 60 minuti: escursione e variazione più rapida."""
    pts = [(t, h) for t, h in zip(times, H) if h is not None and abs(h) < 90000 and t <= NOW + timedelta(minutes=5)]
    if len(pts) < 10:
        return None
    pts.sort()
    last = pts[-1][0]
    win = [h for t, h in pts if t > last - timedelta(minutes=60)]
    rng = max(win) - min(win) if len(win) >= 10 else None
    d = [abs(pts[i][1] - pts[i - 1][1]) / max(1, (pts[i][0] - pts[i - 1][0]).total_seconds() / 60)
         for i in range(1, len(pts)) if pts[i][0] > last - timedelta(minutes=60)]
    dbdt = max(d) if d else None
    # serie per il grafico: ultime 3 ore, un punto ogni 5 minuti (scarto dalla media)
    sp = [(t, h) for t, h in pts if t > last - timedelta(hours=3)]
    m = sum(h for _, h in sp) / len(sp)
    spark = []
    for k in range(36):
        t0 = last - timedelta(minutes=180 - k * 5)
        v = [h for t, h in sp if t0 - timedelta(minutes=5) < t <= t0]
        spark.append(round(sum(v) / len(v) - m, 1) if v else None)
    ml = abs(maglat(st['lat'], st['lon']))
    f = 1.0 if ml >= 60 else 0.5 if ml >= 52 else 0.25   # alle medie latitudini anche piccoli disturbi contano
    lvl = 0
    if rng is not None:
        lvl = 3 if rng >= 600 * f else 2 if rng >= 300 * f else 1 if rng >= 100 * f else 0
    st.update(last=last.strftime('%Y-%m-%dT%H:%M'), lag=round((NOW - last).total_seconds() / 60),
              rng=round(rng, 1) if rng is not None else None, dbdt=round(dbdt, 1) if dbdt is not None else None,
              lvl=lvl, mlat=round(ml, 1), spark=spark)
    return st


def gin_list():
    j = json.loads(get(GIN + 'Request=GetCapabilities&format=json', 60))
    out = []
    for o in j['ObservatoryList']:
        if 'closed' in o['Name'].lower() or o.get('DataEmbargoHours', 0) > 0:
            continue
        lon = o['Longitude'] - 360 if o['Longitude'] > 180 else o['Longitude']
        out.append({'id': o['IagaCode'], 'name': re.sub(r'\s*\(.*\)$', '', o['Name']), 'lat': o['Latitude'], 'lon': lon, 'src': 'INTERMAGNET'})
    return out


GIN_DEBUG = []
def gin_one(st):
    try:
        days = sorted({(NOW - timedelta(hours=2)).strftime('%Y-%m-%d'), NOW.strftime('%Y-%m-%d')})
        times, H = [], []
        for d in days:
            for state in ('best-avail', 'adj-or-rep'):
                try:
                    j = json.loads(get(GIN + f'Request=GetData&format=json&observatoryIagaCode={st["id"]}&samplesPerDay=minute&publicationState={state}&dataStartDate={d}&dataDuration=1', 60))
                    break
                except Exception:
                    j = None
            if not j: continue
            def num(v): return isinstance(v, list) and any(isinstance(x, (int, float)) for x in v[:50] + v[-50:])
            comp = {}
            for k, v in j.items():
                if k.lower() == 'datetime' or not num(v): continue
                key = re.sub(r'[^a-z]', '', k.lower())
                comp[key[-1:].upper() if key[-1:] in 'xyzhdfg' else key.upper()] = v
            tt = [pdt(t) for t in j.get('datetime', [])]
            if 'H' in comp:
                hh = comp['H']
            elif 'X' in comp and 'Y' in comp:
                hh = [math.hypot(x, y) if isinstance(x, (int, float)) and isinstance(y, (int, float)) and abs(x) < 90000 and abs(y) < 90000 else None for x, y in zip(comp['X'], comp['Y'])]
            else:
                if len(GIN_DEBUG) < 3: GIN_DEBUG.append((st['id'], list(j.keys())[:12]))
                continue
            times += tt; H += [h if isinstance(h, (int, float)) and abs(h) < 90000 else None for h in hh]
        r = summarize(st, times, H)
        if not r and len(GIN_DEBUG) < 6: GIN_DEBUG.append((st['id'], 'nessun dato recente', sum(1 for h in H if h is not None)))
        return r
    except Exception as e:
        if len(GIN_DEBUG) < 6: GIN_DEBUG.append((st['id'], str(e)[:80]))
        return None


def usgs_all():
    out = []
    try:
        fs = json.loads(get('https://geomag.usgs.gov/ws/observatories/', 60))['features']
    except Exception as e:
        print('USGS elenco non disponibile', e); return out
    s, e = (NOW - timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M:%SZ'), NOW.strftime('%Y-%m-%dT%H:%M:%SZ')
    def one(f):
        if f['properties'].get('agency') != 'USGS' or f['id'] in ('BDT',) or 'test' in f['properties']['name'].lower() or not f.get('geometry'):
            return None
        lon, lat = f['geometry']['coordinates'][:2]
        st = {'id': f['id'], 'name': f['properties']['name'], 'lat': lat, 'lon': lon - 360 if lon > 180 else lon, 'src': 'USGS'}
        try:
            j = json.loads(get(f'https://geomag.usgs.gov/ws/data/?id={f["id"]}&starttime={s}&endtime={e}&elements=H&sampling_period=60&format=json'))
            vals = next(v['values'] for v in j['values'] if v['id'] == 'H')
            return summarize(st, [pdt(t) for t in j['times']], vals)
        except Exception:
            return None
    with ThreadPoolExecutor(6) as ex:
        out = [r for r in ex.map(one, fs) if r]
    return out


def image_all():
    """Rete IMAGE (FMI): file di testo dell'ultima ora per stazione."""
    out = []
    try:
        t = get('https://space.fmi.fi/image/realtime/UT/', 60)
    except Exception as e:
        print('IMAGE non disponibile', e); return out
    cells = re.findall(r'<td[^>]*>([^<]{2,40})</td>', t)
    sts = []
    for i in range(len(cells) - 2):
        if re.fullmatch(r'[A-Z]{3}', cells[i]) and re.fullmatch(r'-?\d+\.\d+', cells[i + 1]) and re.fullmatch(r'-?\d+\.\d+', cells[i + 2]):
            sts.append({'id': cells[i], 'name': cells[i], 'lat': float(cells[i + 1]), 'lon': float(cells[i + 2]), 'src': 'IMAGE (FMI)'})
    def one(st):
        try:
            txt = get(f'https://space.fmi.fi/image/realtime/UT/{st["id"]}/{st["id"]}data_24.txt')
            times, H = [], []
            for ln in txt.splitlines():
                n = re.findall(r'-?\d+(?:\.\d+)?', ln)
                if len(n) >= 8 and len(n[0]) == 4:   # anno mese giorno ora min sec X Y Z
                    y, mo, d, hh, mi, ss = (int(float(x)) for x in n[:6])
                    x, yv = float(n[6]), float(n[7])
                    times.append(datetime(y, mo, d, hh, mi, ss, tzinfo=timezone.utc))
                    H.append(math.hypot(x, yv) if abs(x) < 90000 and abs(yv) < 90000 else None)
            if not times:
                print('IMAGE formato non riconosciuto', st['id'], txt[:200].replace('\n', ' | '))
            return summarize(st, times, H)
        except Exception:
            return None
    with ThreadPoolExecutor(6) as ex:
        out = [r for r in ex.map(one, sts) if r]
    return out


def main():
    t0 = time.time()
    st = []
    try:
        gl = gin_list(); print('INTERMAGNET:', len(gl), 'osservatori')
        with ThreadPoolExecutor(10) as ex:
            st += [r for r in ex.map(gin_one, gl) if r]
        print('INTERMAGNET con dati recenti:', len(st), '· esempi di stazioni senza:', GIN_DEBUG)
    except Exception as e:
        print('GIN non disponibile', e)
    try: us = usgs_all()
    except Exception as e: print('USGS errore', e); us = []
    try: im = image_all()
    except Exception as e: print('IMAGE errore', e); im = []
    # USGS e IMAGE sono più tempestivi di GIN per le stesse stazioni: sostituiscono il doppione
    for extra in (us, im):
        for s in extra:
            st = [x for x in st if not (x['id'] == s['id'] or (abs(x['lat'] - s['lat']) < .2 and abs(x['lon'] - s['lon']) < .3))] + [s]
    fresh = [s for s in st if s['lag'] <= 90]
    print(f'stazioni con dati: {len(st)}, aggiornate nell\'ultima ora e mezza: {len(fresh)} ({time.time() - t0:.0f} s)')
    json.dump({'updated': NOW.strftime('%Y-%m-%dT%H:%M'), 'stations': sorted(st, key=lambda s: -s['mlat'])}, open(OUT, 'w'), separators=(',', ':'), ensure_ascii=False)


if __name__ == '__main__':
    main()
