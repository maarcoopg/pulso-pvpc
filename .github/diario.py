"""Orquesta el pronóstico diario en GitHub Actions sin fugas de información.

Regla clave: todo lo que entra en el pronóstico se descarga ANTES del corte de las 14:00
(hora peninsular). La ingesta sella la publicación de OMIE con la regla «13:00 del día
anterior» aunque el fichero se descargue más tarde, así que si OMIE publicase con retraso
y lo descargásemos después del corte, el dato se colaría como si hubiera estado a tiempo.

Modos (primer argumento):
- ``diario``: si aún no es la hora de corte, consulta OMIE cada 5 minutos hasta que publique
  el día siguiente (o hasta el corte), descarga REData y Open-Meteo, espera al corte y
  pronostica. Si arranca tarde (GitHub retrasa a veces los cron), NO descarga OMIE: el
  pronóstico se hace sin el día siguiente, como en el backtest cuando OMIE no ha publicado.
  REData y Open-Meteo sí se descargan: su publicación se fecha con reglas que no dependen
  de la hora de descarga (ver ``pulso.ingest.meta`` y ``pulso.features.meteo_publication``).
- ``ensayo``: prueba de tubería en los PR. Descarga todo y pronostica el último corte ya
  pasado; el resultado no se publica.

Escribe la fecha del pronóstico en ``$GITHUB_ENV`` (``FECHA``) para los pasos siguientes.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")
CORTE = (14, 0)
SONDEO = timedelta(minutes=5)
MARGEN = timedelta(minutes=3)  # última consulta a OMIE como muy tarde 3 min antes del corte


def ahora() -> datetime:
    return datetime.now(MADRID)


def ejecutar(*args: str, obligatorio: bool = True) -> int:
    print("$", " ".join(args), flush=True)
    codigo = subprocess.call([sys.executable, "-m", *args])
    if codigo and obligatorio:
        sys.exit(codigo)
    return codigo


def omie_manana_publicado(dia) -> bool:
    from pulso import config
    from pulso.ingest.storage import read_dataset

    spot = read_dataset(config.SPOT_HOURLY_DIR)
    if spot.empty:
        return False
    fechas = spot["start_utc"].dt.tz_convert(MADRID).dt.date
    return int((fechas == dia + timedelta(days=1)).sum()) >= 23


def exportar_fecha(fecha: str) -> None:
    destino = os.environ.get("GITHUB_ENV")
    if destino:
        with open(destino, "a", encoding="utf-8") as f:
            f.write(f"FECHA={fecha}\n")
    print(f"Fecha del pronóstico: {fecha}", flush=True)


def diario() -> None:
    inicio = ahora()
    hoy = inicio.date()
    corte = datetime(hoy.year, hoy.month, hoy.day, *CORTE, tzinfo=MADRID)
    exportar_fecha(hoy.isoformat())

    if inicio < corte - MARGEN:
        print(f"A tiempo: corte {corte:%H:%M}, ahora {inicio:%H:%M}.", flush=True)
        while True:
            ejecutar("pulso.ingest", "--sources", "omie", obligatorio=False)
            if omie_manana_publicado(hoy):
                print("OMIE ya ha publicado mañana.", flush=True)
                break
            if ahora() + SONDEO > corte - MARGEN:
                print("::notice::OMIE no ha publicado mañana antes del corte; "
                      "se pronostica sin ese día.", flush=True)
                break
            time.sleep(SONDEO.total_seconds())
    else:
        print(f"::warning::Arranque tarde ({inicio:%H:%M}, corte {corte:%H:%M}): no se "
              "descarga OMIE para no usar datos publicados después del corte.", flush=True)

    if ejecutar("pulso.ingest", "--sources", "redata", "meteo", obligatorio=False):
        print("::warning::REData/Open-Meteo con errores; se sigue con lo disponible.",
              flush=True)

    espera = (corte + timedelta(minutes=1) - ahora()).total_seconds()
    if espera > 0:
        print(f"Esperando al corte ({espera / 60:.0f} min)...", flush=True)
        time.sleep(espera)
    ejecutar("pulso.forecast", "--run-date", hoy.isoformat())


def ensayo() -> None:
    # Último corte ya pasado (hoy si son más de las 14:00, si no ayer).
    fecha = (ahora() - timedelta(hours=CORTE[0], minutes=CORTE[1] + 1)).date()
    exportar_fecha(fecha.isoformat())
    if ejecutar("pulso.ingest", obligatorio=False):
        print("::warning::La descarga terminó con errores; se sigue.", flush=True)
    ejecutar("pulso.forecast", "--run-date", fecha.isoformat())


if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else "diario"
    {"diario": diario, "ensayo": ensayo}[modo]()
