#!/usr/bin/env python3
"""Archivio e verifica dei modelli di previsione dell'attività geomagnetica (aurora).

Gira ogni 3 ore su GitHub Actions (workflow aurora.yml, repo pubblica Ivancer99/aurora_archiv) e lavora nella cartella indicata:
  snap/AAAA-MM.jsonl   ogni previsione emessa da ogni modello  {model, issued, fc:[[ISO, kp], ...]}
  obs.json             Kp misurato (GFZ Potsdam, indice ufficiale IAGA): {ISO_slot: kp}
  scores.json          affidabilità di ogni modello per anticipo (0-24 / 24-48 / 48-72 h), pesi,
                       coefficienti del nowcast dal vento solare. L'app legge questo file.

Modelli confrontati
  noaa       NOAA SWPC, previsione Kp a 3 giorni (previsori umani + modelli). Storico dal 2022 nell'archivio NCEI.
  gfz_swift  GFZ Potsdam, ensemble Kp guidato dal vento solare SWIFT/PAGER (mediana).
  hpo_*      GFZ Potsdam, modello Hpo guidato da diversi vento solare previsti: NOAA, WSA-Enlil, EUHFORIA, L1 propagato, e la loro media.
  persist    persistenza: l'ultimo Kp misurato resta uguale (riferimento minimo da battere).
  recur27    ricorrenza solare: il Kp di 27 giorni prima (stessa faccia del Sole).
  noaa27     NOAA, previsione a 27 giorni del Kp massimo giornaliero (verificata a parte, per giorno).
Nowcast: Kp stimato dal vento solare a L1 (accoppiamento di Newell), coefficienti ricalcolati a ogni giro.
"""
import gzip, io, json, math, os, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

UA = {'User-Agent': 'MeteoApp/1.1 (+https://github.com/Ivancer99/meteo)'}
OUT = sys.argv[1] if len(sys.argv) > 1 else '.'
DIAG = '--diag' in sys.argv
UTC = timezone.utc
NOW = datetime.now(UTC)
MON = {m: i + 1 for i, m in enumerate('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split())}
NCEI = 'https://www.ngdc.noaa.gov/stp/space-weather/swpc-products/daily_reports/'
LEADS = [('0-24', 0, 24), ('24-48', 24, 48), ('48-72', 48, 72)]
GFZ_HPO = 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/Hpo/json/'
HPO = {'hpo_mean': 'hpo_forecast_mean_Kp.json', 'hpo_swpc': 'hpo_forecast_swpc_Kp.json', 'hpo_enlil': 'hpo_forecast_enlil_Kp.json',
       'hpo_euhforia': 'hpo_forecast_euhforia_Kp.json', 'hpo_aceprop': 'hpo_forecast_aceprop_Kp.json'}
NAMES = {'noaa': 'NOAA SWPC (3 giorni)', 'gfz_swift': 'GFZ ensemble SWIFT/PAGER', 'hpo_mean': 'GFZ Hpo (media dei modelli)',
         'hpo_swpc': 'GFZ Hpo da vento solare NOAA', 'hpo_enlil': 'GFZ Hpo da WSA-Enlil', 'hpo_euhforia': 'GFZ Hpo da EUHFORIA',
         'hpo_aceprop': 'GFZ Hpo da L1 propagato',
         'persist': 'Persistenza (riferimento)', 'recur27': 'Ricorrenza 27 giorni (riferimento)'}


def get(url, timeout=40, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                b = r.read()
                return gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b
        except Exception as e:
            if i == tries - 1 or (hasattr(e, 'code') and e.code in (400, 403, 404)):
                raise
            time.sleep(3 * (i + 1))


def text(url, **k): return get(url, **k).decode('utf-8', 'replace')
def jget(url, **k): return json.loads(get(url, **k))
def iso(d): return d.strftime('%Y-%m-%dT%H:%M')
def slot(d): return d.replace(hour=d.hour // 3 * 3, minute=0, second=0, microsecond=0)
def pdt(s): return datetime.fromisoformat(s.replace('Z', '+00:00')[:16]).replace(tzinfo=UTC)
def log(*a): print(*a, flush=True)


def diag(name, url, n=700):
    """Primo giro: annota il formato reale di ogni fonte (serve a scrivere/controllare i parser dell'app)."""
    try:
        b = get(url, tries=1)
        t = b.decode('utf-8', 'replace') if b[:1] in b'{[<:#' or b'<' in b[:50] or b[:4].isascii() else '(binario)'
        if '<html' in t[:3000].lower() or '<!doctype' in t[:200].lower():
            links = sorted(set(re.findall(r'(?:src|href)=["\']?([^"\' >]+)', t)))
            t = 'LINK: ' + ' | '.join(l for l in links if not l.startswith('?C='))[:n]
        log(f'\n--- {name} · {len(b)} byte · {url}\n{t[:n]}')
    except Exception as e:
        log(f'\n--- {name} · ERRORE {e} · {url}')


# ---------------------------------------------------------------- parser
def parse_3day(t):
    """Testo NOAA '3-Day Forecast' (anche dall'archivio NCEI) -> (emesso, [(slot, kp)])."""
    m = re.search(r':Issued:\s*(\d{4}) (\w{3}) (\d{1,2}) (\d{2})(\d{2}) UTC', t)
    if not m: return None, []
    issued = datetime(int(m[1]), MON[m[2]], int(m[3]), int(m[4]), int(m[5]), tzinfo=UTC)
    i = t.find('Kp index breakdown')
    if i < 0: return issued, []
    lines = t[i:].splitlines()
    dates = None; out = []
    for ln in lines[1:20]:
        ds = re.findall(r'([A-Z][a-z]{2})\s+(\d{1,2})', ln)
        if dates is None and len(ds) >= 3 and 'UT' not in ln:
            dates = []
            for mo, dd in ds[:3]:
                y = issued.year + (1 if MON[mo] < issued.month - 6 else 0)
                dates.append(datetime(y, MON[mo], int(dd), tzinfo=UTC))
            continue
        r = re.match(r'\s*(\d{2})-(\d{2})UT\s+(.*)', ln)
        if r and dates:
            vals = re.findall(r'(\d+(?:\.\d+)?)(?:\s*\(G\d\))?', r[3])
            for k, v in enumerate(vals[:3]):
                out.append((dates[k] + timedelta(hours=int(r[1])), float(v)))
    return issued, out


def parse_27day(t):
    m = re.search(r':Issued:\s*(\d{4}) (\w{3}) (\d{1,2}) (\d{2})(\d{2}) UTC', t)
    if not m: return None, []
    issued = datetime(int(m[1]), MON[m[2]], int(m[3]), int(m[4]), int(m[5]), tzinfo=UTC)
    rows = re.findall(r'^(\d{4}) (\w{3}) (\d{1,2})\s+\d+\s+\d+\s+(\d+(?:\.\d+)?)\s*$', t, re.M)
    return issued, [(datetime(int(y), MON[mo], int(d), tzinfo=UTC), float(k)) for y, mo, d, k in rows]


def parse_gfz_swift(j):
    """JSON a colonne {'Time (UTC)': {'0': 'DD-MM-YYYY HH:MM'}, 'median': {...}, ...}."""
    tk = next(k for k in j if k.lower().startswith('time'))
    out = []
    for i, t in j[tk].items():
        d = datetime.strptime(t, '%d-%m-%Y %H:%M').replace(tzinfo=UTC)
        row = {k: j[k].get(i) for k in ('median', 'minimum', 'maximum', '0.25-quantile', '0.75-quantile') if k in j}
        if row.get('median') is not None: out.append((d, row))
    return out


def table_rows(j):
    """Prodotti NOAA: tabella con intestazione [[col..],[..]] oppure lista di oggetti -> lista di dict."""
    if isinstance(j, list) and j and isinstance(j[0], list):
        h = j[0]; return [dict(zip(h, r)) for r in j[1:]]
    return j if isinstance(j, list) else []


def fnum(v):
    try: return float(v)
    except Exception: return None


# ---------------------------------------------------------------- archivio
def load_snaps():
    snaps = []
    d = os.path.join(OUT, 'snap')
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        with open(os.path.join(d, f)) as fh:
            snaps += [json.loads(l) for l in fh if l.strip()]
    return snaps


def add_snap(snaps, seen, model, issued, fc, extra=None):
    key = (model, iso(issued))
    if key in seen or not fc: return False
    seen.add(key)
    s = {'model': model, 'issued': iso(issued), 'fc': [[iso(t), round(v, 2)] for t, v in fc]}
    if extra: s.update(extra)
    snaps.append(s)
    return True


def save_snaps(snaps):
    d = os.path.join(OUT, 'snap'); os.makedirs(d, exist_ok=True)
    by = {}
    for s in snaps: by.setdefault(s['issued'][:7], []).append(s)
    for k, v in by.items():
        v.sort(key=lambda s: (s['issued'], s['model']))
        with open(os.path.join(d, k + '.jsonl'), 'w') as fh:
            fh.write('\n'.join(json.dumps(s, separators=(',', ':')) for s in v) + '\n')


def fetch_obs(obs, days):
    """Kp ufficiale GFZ (definitivo o nowcast) per gli ultimi `days` giorni."""
    st = (NOW - timedelta(days=days)).strftime('%Y-%m-%dT00:00:00Z')
    en = NOW.strftime('%Y-%m-%dT23:59:59Z')
    for host in ('https://kp.gfz.de', 'https://kp.gfz-potsdam.de'):
        try:
            j = jget(f'{host}/app/json/?start={st}&end={en}&index=Kp', timeout=90)
            done = NOW - timedelta(hours=3, minutes=40)      # solo intervalli di 3 ore già chiusi e calcolati
            for t, v in zip(j['datetime'], j['Kp']):
                if v is not None and v >= 0 and pdt(t) <= done: obs[iso(pdt(t))] = round(float(v), 3)
            log(f'Kp misurato GFZ: {len(j["Kp"])} valori ({host})')
            return
        except Exception as e:
            log('GFZ Kp non disponibile da', host, e)


def ncei_files(kind, pat, days):
    """Elenco dei file nell'archivio NCEI degli ultimi `days` giorni (cartelle per anno, eventualmente per mese)."""
    base = NCEI + kind + '/'
    found = []
    def ls(u):
        try: return re.findall(r'href="([^"?/#][^"]*)"', text(u, timeout=60))
        except Exception as e: log('NCEI elenco non disponibile', u, e); return []
    first = ls(base)
    years = [h for h in first if re.match(r'\d{4}/?$', h)]
    dirs = [base + y.rstrip('/') + '/' for y in years if int(y[:4]) >= (NOW - timedelta(days=days)).year] or [base]
    for d in dirs:
        hs = ls(d)
        months = [h for h in hs if re.match(r'\d{2}/?$', h)]
        if months:
            for mth in months: found += [d + mth.rstrip('/') + '/' + h for h in ls(d + mth.rstrip('/') + '/') if re.search(pat, h)]
        else:
            found += [d + h for h in hs if re.search(pat, h)]
    lim = (NOW - timedelta(days=days)).strftime('%Y%m%d')
    out = []
    for u in found:
        m = re.search(r'(\d{8})', u.rsplit('/', 1)[-1])
        if m and m[1] >= lim: out.append(u)
    log(f'NCEI {kind}: {len(out)} file negli ultimi {days} giorni (cartelle: {len(dirs)})')
    return sorted(set(out))


def backfill_noaa(snaps, seen, days):
    have = {s['issued'] for s in snaps if s['model'] == 'noaa'}
    files = [u for u in ncei_files('3day_forecast', r'three_day_forecast\.txt$|3day', days)]
    todo = []
    for u in files:
        m = re.search(r'(\d{8})(\d{4})', u.rsplit('/', 1)[-1])
        if m and f'{m[1][:4]}-{m[1][4:6]}-{m[1][6:]}T{m[2][:2]}:{m[2][2:]}' in have: continue
        todo.append(u)
    def one(u):
        try: return parse_3day(text(u, timeout=60))
        except Exception as e: return None, []
    n = 0
    with ThreadPoolExecutor(6) as ex:
        for issued, fc in ex.map(one, todo):
            if issued and fc and add_snap(snaps, seen, 'noaa', issued, fc, {'src': 'ncei'}): n += 1
    log(f'Storico NOAA aggiunto: {n} previsioni')


def backfill_27(snaps, seen, days):
    have = {s['issued'][:10] for s in snaps if s['model'] == 'noaa27'}
    files = ncei_files('27day_outlook', r'27(DO|day)', days)
    n = 0
    for u in files:
        m = re.search(r'(\d{8})', u.rsplit('/', 1)[-1])
        if m and f'{m[1][:4]}-{m[1][4:6]}-{m[1][6:]}' in have: continue
        try:
            issued, fc = parse_27day(text(u, timeout=60))
            if issued and add_snap(snaps, seen, 'noaa27', issued, fc): n += 1
        except Exception: pass
    log(f'Storico NOAA 27 giorni aggiunto: {n}')


# ---------------------------------------------------------------- verifica
def score(snaps, obs, window_days):
    lim = iso(NOW - timedelta(days=window_days))
    acc = {}
    for s in snaps:
        if s['model'] == 'noaa27' or s['issued'] < lim: continue
        iss = pdt(s['issued'])
        for t, v in s['fc']:
            o = obs.get(t)
            if o is None: continue
            lead = (pdt(t) - iss).total_seconds() / 3600
            if lead < 0: continue
            for name, a, b in LEADS:
                if a <= lead < b:
                    x = acc.setdefault(s['model'], {}).setdefault(name, {'n': 0, 'ae': 0, 'se': 0, 'b': 0, 'hit': 0, 'miss': 0, 'fa': 0, 'n4': 0, 'ae4': 0})
                    e = v - o
                    x['n'] += 1; x['ae'] += abs(e); x['se'] += e * e; x['b'] += e
                    if o >= 4: x['n4'] += 1; x['ae4'] += abs(e)
                    if v >= 4.67 and o >= 4.67: x['hit'] += 1
                    elif o >= 4.67: x['miss'] += 1
                    elif v >= 4.67: x['fa'] += 1
    res = {}
    for m, L in acc.items():
        res[m] = {}
        for name, x in L.items():
            if not x['n']: continue
            res[m][name] = {'n': x['n'], 'mae': round(x['ae'] / x['n'], 3), 'rmse': round(math.sqrt(x['se'] / x['n']), 3),
                            'bias': round(x['b'] / x['n'], 3), 'mae_active': round(x['ae4'] / x['n4'], 3) if x['n4'] else None, 'n_active': x['n4'],
                            'storms': {'hit': x['hit'], 'miss': x['miss'], 'false': x['fa']}}
    return res


def score27(snaps, obs, window_days):
    daymax = {}
    for t, v in obs.items(): daymax[t[:10]] = max(daymax.get(t[:10], 0), v)
    lim = iso(NOW - timedelta(days=window_days)); bins = {}
    for s in snaps:
        if s['model'] != 'noaa27' or s['issued'] < lim: continue
        iss = s['issued'][:10]
        for t, v in s['fc']:
            o = daymax.get(t[:10])
            if o is None: continue
            ld = (pdt(t[:10] + 'T00:00') - pdt(iss + 'T00:00')).days
            if ld < 1: continue
            b = '1-7' if ld <= 7 else '8-14' if ld <= 14 else '15-27'
            x = bins.setdefault(b, [0, 0, 0]); x[0] += 1; x[1] += abs(v - o); x[2] += v - o
    # riferimento: il massimo di 27 giorni prima
    ref = [abs(daymax[d] - daymax[(pdt(d + 'T00:00') - timedelta(days=27)).strftime('%Y-%m-%d')]) for d in daymax
           if (pdt(d + 'T00:00') - timedelta(days=27)).strftime('%Y-%m-%d') in daymax and d >= lim[:10]]
    return {'noaa27': {b: {'n': x[0], 'mae': round(x[1] / x[0], 3), 'bias': round(x[2] / x[0], 3)} for b, x in bins.items() if x[0]},
            'recur27': {'all': {'n': len(ref), 'mae': round(sum(ref) / len(ref), 3)}} if ref else {}}


def baselines(snaps, seen, obs):
    """Persistenza e ricorrenza a 27 giorni ricostruite per ogni emissione NOAA (stessi istanti, confronto alla pari)."""
    for s in [s for s in snaps if s['model'] == 'noaa']:
        iss = pdt(s['issued'])
        prev = obs.get(iso(slot(iss) - timedelta(hours=3)))
        times = [t for t, _ in s['fc']]
        if prev is not None:
            add_snap(snaps, seen, 'persist', iss, [(pdt(t), prev) for t in times])
        r = [(pdt(t), obs.get(iso(pdt(t) - timedelta(days=27)))) for t in times]
        if all(v is not None for _, v in r): add_snap(snaps, seen, 'recur27', iss, r)


def newell_fit(obs):
    """Nowcast: Kp ≈ a + b·log(1 + Φ/1000), Φ = accoppiamento di Newell medio nell'ora prima dello slot.
    Dati: vento solare in tempo reale NOAA degli ultimi 7 giorni. Restituisce coefficienti e errore."""
    try:
        mag = jget('https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json', timeout=120)
        wind = jget('https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json', timeout=120)
    except Exception as e:
        log('vento solare RTSW non disponibile', e); return None
    v = {}
    for r in wind:
        sp = fnum(r.get('proton_speed'))
        if sp and (r.get('active') or r['time_tag'][:16] not in v): v[r['time_tag'][:16]] = sp
    phi = {}
    for r in mag:
        if not r.get('active'): continue
        t = r['time_tag'][:16]; by, bz = fnum(r.get('by_gsm')), fnum(r.get('bz_gsm')); sp = v.get(t)
        if None in (by, bz, sp): continue
        bt = math.hypot(by, bz); th = math.atan2(by, bz)
        phi[t] = sp ** (4 / 3) * bt ** (2 / 3) * abs(math.sin(th / 2)) ** (8 / 3)
    if phi: log(f'vento solare RTSW: {len(phi)} minuti, da {min(phi)} a {max(phi)}')
    # medie per slot di 3 ore (dall'ora prima dello slot alla fine): si accumulano giro dopo giro nel file phi.json
    pf = os.path.join(OUT, 'phi.json')
    store = json.load(open(pf)) if os.path.exists(pf) else {}
    for k in {iso(slot(pdt(t))) for t in phi}:
        t0 = pdt(k); ts = [iso(t0 + timedelta(minutes=m)) for m in range(-60, 180)]
        vals = [phi[t] for t in ts if t in phi]
        if len(vals) >= 180: store[k] = round(sum(vals) / len(vals), 1)
    lim = iso(NOW - timedelta(days=365)); store = {k: v for k, v in store.items() if k >= lim}
    json.dump(store, open(pf, 'w'), separators=(',', ':'), sort_keys=True)
    X, Y = [], []
    for k, o in obs.items():
        if k in store: X.append(math.log(1 + store[k] / 1000)); Y.append(o)
    if len(X) < 8: log('nowcast: ancora pochi dati', len(X)); return None
    mx, my = sum(X) / len(X), sum(Y) / len(Y)
    sxx = sum((x - mx) ** 2 for x in X); b = sum((x - mx) * (y - my) for x, y in zip(X, Y)) / sxx; a = my - b * mx
    mae = sum(abs(a + b * x - y) for x, y in zip(X, Y)) / len(X)
    log(f'nowcast Newell: a={a:.3f} b={b:.3f} MAE={mae:.2f} su {len(X)} slot')
    return {'a': round(a, 4), 'b': round(b, 4), 'mae': round(mae, 3), 'n': len(X), 'formula': 'Kp = a + b*ln(1 + Phi/1000), Phi = v^(4/3) Bt^(2/3) sin^(8/3)(theta/2) medio sullo slot'}


def main():
    os.makedirs(OUT, exist_ok=True)
    if DIAG:
        for n, u in [('OVATION', 'https://services.swpc.noaa.gov/json/ovation_aurora_latest.json'),
                     ('Kp NOAA', 'https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json'),
                     ('Kp previsto NOAA', 'https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json'),
                     ('Kp 1 min', 'https://services.swpc.noaa.gov/json/planetary_k_index_1m.json'),
                     ('mag 2h', 'https://services.swpc.noaa.gov/products/solar-wind/mag-2-hour.json'),
                     ('plasma 2h', 'https://services.swpc.noaa.gov/products/solar-wind/plasma-2-hour.json'),
                     ('RTSW mag', 'https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json'),
                     ('RTSW vento', 'https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json'),
                     ('3 giorni', 'https://services.swpc.noaa.gov/text/3-day-forecast.txt'),
                     ('27 giorni', 'https://services.swpc.noaa.gov/text/27-day-outlook.txt'),
                     ('allerte', 'https://services.swpc.noaa.gov/products/alerts.json'),
                     ('animazione', 'https://services.swpc.noaa.gov/products/animations/ovation_north_24h.json'),
                     ('GFZ SWIFT', 'https://spaceweather.gfz.de/fileadmin/Kp-Forecast/CSV/kp_product_file_FORECAST_PAGER_SWIFT_LAST.json'),
                     ('GFZ Hpo dir', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/'),
                     ('GFZ Hpo H', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/H/'),
                     ('GFZ Hp30', 'https://kp.gfz.de/app/json/?start=' + (NOW - timedelta(hours=6)).strftime('%Y-%m-%dT%H:00:00Z') + '&end=' + NOW.strftime('%Y-%m-%dT%H:59:59Z') + '&index=Hp30'),
                     ('FMI R', 'https://space.fmi.fi/MIRACLE/RWC/data/r_index_latest_en.json'),
                     ('FMI RX', 'https://space.fmi.fi/MIRACLE/RWC/data/RX_latest_en.json'),
                     ('AuroraWatch', 'https://aurorawatch-api.lancs.ac.uk/0.2/status/current-status.xml'),
                     ('NCEI', NCEI), ('NCEI 3d', NCEI + '3day_forecast/'),
                     ('Hpo mean Kp', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/Hpo/json/hpo_forecast_mean_Kp.json'),
                     ('Hpo swpc Kp', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/Hpo/json/hpo_forecast_swpc_Kp.json'),
                     ('Hpo enlil Kp', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/Hpo/json/hpo_forecast_enlil_Kp.json'),
                     ('Hpo bars K', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/H/json/forecast_mean_bars_K.json'),
                     ('NCEI elenco', NCEI), ('GFZ Hpo json', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/H/json/'),
                     ('GFZ Hpo Hpo json', 'https://isdc-data.gfz.de/geomagnetism/HpoForecast/v0102/output/Hpo/json/'),
                     ('Kiruna', 'https://www.irf.se/en/forskning/kago/firmamentkamera/'),
                     ('SGO', 'https://www.sgo.fi/Data/RealTime/allinone.php'),
                     ('UiT', 'https://site.uit.no/spaceweather/data-and-products/aurora/'),
                     ('KHO', 'https://kho.unis.no/Quicklooks/'),
                     ('FMI aurorasnow', 'https://aurorasnow.fmi.fi/public_service/'),
                     ('FMI RAF', 'https://space.fmi.fi/image/realtime/SSA/RAF_SSA/raf_ssa_esc.php'),
                     ('AuroraMAX', 'https://auroramax.phys.ucalgary.ca/recent/recent_1080p.jpg'),
                     ('Alaska', 'https://allsky.gi.alaska.edu/'),
                     ('UAF', 'https://www.gi.alaska.edu/monitors/aurora-forecast'),
                     ('Islanda', 'https://en.vedur.is/weather/forecasts/aurora/'),
                     ('EUMETSAT', 'https://view.eumetsat.int/geoserver/ows?service=WMS&version=1.3.0&request=GetMap&layers=msg_fes:ir108&styles=&crs=EPSG:3857&bbox=0,6000000,2000000,8000000&width=64&height=64&format=image/png')]:
            diag(n, u, 3000 if n in ('NCEI elenco', 'GFZ Hpo json', 'GFZ Hpo Hpo json', 'Kiruna', 'SGO', 'UiT', 'KHO', 'FMI aurorasnow', 'FMI RAF', 'Alaska', 'UAF', 'Islanda', 'FMI R', 'FMI RX') else 1500 if n.startswith('Hpo') else 500)

    snaps = load_snaps(); seen = {(s['model'], s['issued']) for s in snaps}
    obs_f = os.path.join(OUT, 'obs.json')
    obs = json.load(open(obs_f)) if os.path.exists(obs_f) else {}
    first = not obs
    fetch_obs(obs, 400 if first else 10)

    # --- previsioni di adesso
    try:
        issued, fc = parse_3day(text('https://services.swpc.noaa.gov/text/3-day-forecast.txt'))
        log('NOAA 3 giorni:', issued, len(fc), 'valori', 'nuova' if add_snap(snaps, seen, 'noaa', issued, fc) else 'già salvata')
    except Exception as e: log('NOAA 3 giorni non disponibile', e)
    try:
        issued, fc = parse_27day(text('https://services.swpc.noaa.gov/text/27-day-outlook.txt'))
        if issued: add_snap(snaps, seen, 'noaa27', issued, fc); log('NOAA 27 giorni:', issued, len(fc))
    except Exception as e: log('NOAA 27 giorni non disponibile', e)
    try:
        rows = parse_gfz_swift(jget('https://spaceweather.gfz.de/fileadmin/Kp-Forecast/CSV/kp_product_file_FORECAST_PAGER_SWIFT_LAST.json'))
        # emissione = primo slot del file (la previsione parte dall'ora in cui è prodotta)
        iss = rows[0][0]
        ok = add_snap(snaps, seen, 'gfz_swift', iss, [(t, r['median']) for t, r in rows],
                      {'q': [[iso(t), r.get('minimum'), r.get('0.25-quantile'), r.get('0.75-quantile'), r.get('maximum')] for t, r in rows]})
        log('GFZ SWIFT:', iss, len(rows), 'valori', 'nuova' if ok else 'già salvata')
    except Exception as e: log('GFZ SWIFT non disponibile', e)
    for m, f in HPO.items():
        try:
            j = jget(GFZ_HPO + f, tries=2)
            d = j.get('MEDIAN', j) if isinstance(j, dict) else {}
            rows = sorted((pdt(k), float(v)) for k, v in d.items() if v is not None)
            if rows and rows[-1][0] < NOW:
                log(m, 'fermo: ultima previsione per', rows[-1][0]); continue
            if rows:
                ok = add_snap(snaps, seen, m, rows[0][0], rows)
                log(f'{m}: {rows[0][0]} {len(rows)} valori', 'nuova' if ok else 'già salvata')
        except Exception as e: log(m, 'non disponibile', e)

    # --- storico (solo il primo giro o se manca) e riferimenti
    if first or not any(s['model'] == 'noaa' and s.get('src') == 'ncei' for s in snaps):
        backfill_noaa(snaps, seen, 400)
        backfill_27(snaps, seen, 400)
    baselines(snaps, seen, obs)

    # --- punteggi
    sc = {'updated': iso(NOW), 'source_obs': 'GFZ Potsdam Kp (CC BY 4.0)', 'names': NAMES,
          'w30': score(snaps, obs, 30), 'w90': score(snaps, obs, 90), 'w365': score(snaps, obs, 365),
          'daily27': score27(snaps, obs, 365), 'nowcast': newell_fit(obs),
          'counts': {m: sum(1 for s in snaps if s['model'] == m) for m in set(s['model'] for s in snaps)}}
    # pesi per anticipo: 1/MAE² sugli ultimi 90 giorni (se pochi dati, 365). Anche persistenza e ricorrenza
    # entrano nella media: se battono i previsori, è giusto che contino.
    sc['weights'] = {}
    for name, _, _ in LEADS:
        w = {}
        for m in ('noaa', 'gfz_swift', 'persist', 'recur27', *HPO):
            x = (sc['w90'].get(m) or {}).get(name)
            if not x or x['n'] < 40: x = (sc['w365'].get(m) or {}).get(name)
            if x and x['n'] >= 40 and x['mae'] > 0: w[m] = 1 / x['mae'] ** 2
        t = sum(w.values())
        sc['weights'][name] = {m: round(v / t, 3) for m, v in w.items()} if t else {}
    best = {}
    for name, _, _ in LEADS:
        c = [(x[name]['mae'], m) for m, x in sc['w90'].items() if name in x and x[name]['n'] >= 20]
        if c: best[name] = min(c)[1]
    sc['best'] = best
    # ultime previsioni (per l'app: storico delle emissioni recenti per i grafici)
    sc['latest'] = {m: max((s for s in snaps if s['model'] == m), key=lambda s: s['issued'], default=None) for m in ('noaa', 'gfz_swift', *HPO)}
    sc['obs_recent'] = {k: v for k, v in sorted(obs.items())[-8 * 10:]}

    # pulizia: tieni 2 anni
    lim = iso(NOW - timedelta(days=730))
    snaps = [s for s in snaps if s['issued'] >= lim]
    obs = {k: v for k, v in obs.items() if k >= lim}
    save_snaps(snaps)
    json.dump(obs, open(obs_f, 'w'), separators=(',', ':'), sort_keys=True)
    json.dump(sc, open(os.path.join(OUT, 'scores.json'), 'w'), indent=1, ensure_ascii=False)
    log('\nPUNTEGGI (ultimi 90 giorni):', json.dumps({m: {k: (v['mae'], v['n']) for k, v in x.items()} for m, x in sc['w90'].items()}, ensure_ascii=False))
    log('Pesi:', sc['weights'], 'Migliori:', best)


if __name__ == '__main__':
    main()
