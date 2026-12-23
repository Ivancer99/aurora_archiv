# Archivio aurora

Dati pubblici usati dalla sezione **Aurora** dell'app Meteo.

Ogni 3 ore il workflow `aurora.yml` esegue `tools/aurora_archive.py`, che:

- salva la previsione del Kp emessa da ogni modello (`snap/AAAA-MM.jsonl`): NOAA SWPC (3 giorni e 27 giorni), GFZ Potsdam ensemble SWIFT, GFZ Hpo (media, vento NOAA, WSA-Enlil, EUHFORIA, L1 propagato);
- scarica il Kp ufficiale misurato da GFZ Potsdam (`obs.json`) e le medie del vento solare (`phi.json`);
- confronta ogni previsione con il misurato e scrive `scores.json`: errore medio per anticipo (0-24, 24-48, 48-72 ore), pesi 1/errore², modello migliore, coefficienti del Kp stimato dal vento solare.

Riferimenti semplici inclusi nel confronto: persistenza (il Kp resta uguale) e ricorrenza a 27 giorni.
Lo storico NOAA dell'ultimo anno viene dall'archivio NCEI.

Fonti: NOAA SWPC, NOAA NCEI, GFZ Potsdam (Kp e previsioni, CC BY 4.0).

Ogni giro controlla anche le webcam del cielo (`tools/aurora_cams.py` → `cams.json`): raggiungibilità e ora dell'ultima immagine.
