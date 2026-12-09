"""Orquesta el pronóstico diario en GitHub Actions sin fugas de información.

Regla clave: lo que entra en el pronóstico de hoy se descargó ANTES del corte de las 14:00
(hora peninsular). La ingesta sella la publicación de OMIE con la regla «13:00 del día
anterior» aunque el fichero se descargue más tarde, así que si OMIE publicase con retraso
y lo descargásemos después del corte, el dato se colaría como si hubiera estado a tiempo.

GitHub retrasa a menudo los cron varias horas, así que la ejecución se adapta a la hora a
la que arranca realmente (primer argumento ``diario``):

- **temprano** (más de ``VENTANA`` antes del corte): descarga todas las fuentes con un plazo
  duro antes del corte y termina sin pronosticar. Los datos se suben a main y la ejecución
  siguiente (a tiempo o tarde) parte de ellos. No espera horas a que llegue el corte.
- **a tiempo** (dentro de la ventana): consulta OMIE cada 5 minutos hasta que publique el
  día siguiente (o hasta 10 minutos antes del corte), descarga REData y Open-Meteo, espera
  al corte y pronostica.
- **tarde** (ya pasado el corte, o casi): pronostica PRIMERO con lo que ya estaba guardado
  (todo observado antes del corte) y DESPUÉS descarga todas las fuentes. Esas descargas no
  entran en el pronóstico de hoy, pero dejan los datos al día para mañana: así unos cuantos
  arranques tarde seguidos ya no congelan los datos.

En cualquier modo, si una descarga con plazo no termina antes del corte, el trabajo falla y
no se publica nada (el checkout es efímero).

``ensayo`` es la prueba de tubería de los PR: descarga todo y pronostica el último corte ya
pasado; el resultado no se publica.

Escribe en ``$GITHUB_ENV`` ``FECHA`` (fecha de referencia) y ``PRONOSTICO`` (1 si se ha
calculado un pronóstico, 0 si solo se han actualizado datos) para los pasos siguientes.
``PULSO_AHORA`` (ISO 8601) sustituye a la hora actual al arrancar; solo en simulaciones
locales con ``PULSO_DATA_DIR`` apuntando a una copia de los datos.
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
MARGEN = timedelta(minutes=10)  # última consulta a OMIE como muy tarde 10 min antes del corte
VENTANA = timedelta(hours=2, minutes=30)  # antes de esto, solo se actualizan datos
FUENTES = ("omie", "redata", "meteo")

_DESFASE = timedelta(0)


def ahora() -> datetime:
    return datetime.now(MADRID) + _DESFASE


def ejecutar(*args: str, obligatorio: bool = True, limite: datetime | None = None) -> int:
    """Ejecuta ``python -m <args>``. Con ``limite``, lo corta si llega a esa hora (y falla)."""
    print("$", " ".join(args), flush=True)
    plazo = None if limite is None else (limite - ahora()).total_seconds()
    if plazo is not None and plazo <= 0:
        sys.exit(f"::error::Sin tiempo antes del corte para: {' '.join(args)}")
    try:
        codigo = subprocess.call([sys.executable, "-m", *args], timeout=plazo)
    except subprocess.TimeoutExpired:
        sys.exit(f"::error::Descarga no terminada antes del corte: {' '.join(args)}. "
                 "No se publica nada.")
    if codigo and obligatorio:
        sys.exit(codigo)
    return codigo


def descargar(fuente: str, limite: datetime | None = None) -> None:
    # Cada fuente por separado: un fallo de REData no impide descargar Open-Meteo.
    if ejecutar("pulso.ingest", "--sources", fuente, obligatorio=False, limite=limite):
        print(f"::warning::{fuente} con errores; se sigue con lo disponible.", flush=True)


def omie_manana_publicado(dia) -> bool:
    from pulso import config
    from pulso.ingest.storage import read_dataset

    spot = read_dataset(config.SPOT_HOURLY_DIR)
    if spot.empty:
        return False
    fechas = spot["start_utc"].dt.tz_convert(MADRID).dt.date
    return int((fechas == dia + timedelta(days=1)).sum()) >= 23


def descargado_tras_el_corte(corte: datetime) -> list[str]:
    """Conjuntos con alguna fila descargada después del corte (riesgo de fuga si se usan).

    Pasa si alguien relanza con ``forzar`` después de un arranque tarde que ya descargó
    datos nuevos. Open-Meteo no se mira: sus filas se fechan con la hora real de cada
    pasada del modelo, no con la de descarga.
    """
    import pandas as pd

    from pulso import config
    from pulso.ingest.storage import read_dataset

    limite = pd.Timestamp(corte)
    malos = []
    for nombre in ("OMIE_RAW_DIR", "SPOT_HOURLY_DIR", "PVPC_DIR", "DEMAND_DIR"):
        datos = read_dataset(getattr(config, nombre))
        if "downloaded_utc" in datos and (datos["downloaded_utc"] > limite).any():
            malos.append(nombre)
    return malos


def exportar(**valores: str) -> None:
    destino = os.environ.get("GITHUB_ENV")
    if destino:
        with open(destino, "a", encoding="utf-8") as f:
            for clave, valor in valores.items():
                f.write(f"{clave}={valor}\n")
    print(" · ".join(f"{k}={v}" for k, v in valores.items()), flush=True)


def diario() -> None:
    inicio = ahora()
    hoy = inicio.date()
    corte = datetime(hoy.year, hoy.month, hoy.day, *CORTE, tzinfo=MADRID)
    limite = corte - timedelta(minutes=1)

    if inicio < corte - VENTANA:
        exportar(FECHA=hoy.isoformat(), PRONOSTICO="0")
        print(f"Temprano ({inicio:%H:%M}, corte {corte:%H:%M}): solo se actualizan datos; "
              "el pronóstico lo hará una ejecución posterior.", flush=True)
        for fuente in FUENTES:
            descargar(fuente, limite=limite)
        return

    exportar(FECHA=hoy.isoformat(), PRONOSTICO="1")
    if inicio < corte - MARGEN:
        print(f"A tiempo: corte {corte:%H:%M}, ahora {inicio:%H:%M}.", flush=True)
        while True:
            ejecutar("pulso.ingest", "--sources", "omie", obligatorio=False, limite=limite)
            if omie_manana_publicado(hoy):
                print("OMIE ya ha publicado mañana.", flush=True)
                break
            if ahora() + SONDEO > corte - MARGEN:
                print("::notice::OMIE no ha publicado mañana antes del corte; "
                      "se pronostica sin ese día.", flush=True)
                break
            time.sleep(SONDEO.total_seconds())
        for fuente in ("redata", "meteo"):
            descargar(fuente, limite=limite)
        espera = (corte + timedelta(minutes=1) - ahora()).total_seconds()
        if espera > 0:
            print(f"Esperando al corte ({espera / 60:.0f} min)...", flush=True)
            time.sleep(espera)
        ejecutar("pulso.forecast", "--run-date", hoy.isoformat())
        return

    print(f"::warning::Arranque tarde ({inicio:%H:%M}, corte {corte:%H:%M}): se pronostica "
          "con los datos ya guardados (observados antes del corte) y después se descargan "
          "datos nuevos para mañana.", flush=True)
    espera = (corte + timedelta(minutes=1) - ahora()).total_seconds()
    if espera > 0:  # arranque entre corte - MARGEN y el corte
        time.sleep(espera)
    malos = descargado_tras_el_corte(corte)
    if malos:
        sys.exit("::error::Hay datos descargados después del corte de hoy "
                 f"({', '.join(malos)}): el pronóstico de hoy ya no se puede rehacer sin "
                 "fuga. No se publica nada.")
    ejecutar("pulso.forecast", "--run-date", hoy.isoformat())
    for fuente in FUENTES:
        descargar(fuente)


def ensayo() -> None:
    # Último corte ya pasado (hoy si son más de las 14:00, si no ayer).
    fecha = (ahora() - timedelta(hours=CORTE[0], minutes=CORTE[1] + 1)).date()
    exportar(FECHA=fecha.isoformat(), PRONOSTICO="1")
    if ejecutar("pulso.ingest", obligatorio=False):
        print("::warning::La descarga terminó con errores; se sigue.", flush=True)
    ejecutar("pulso.forecast", "--run-date", fecha.isoformat())


if __name__ == "__main__":
    if os.environ.get("PULSO_AHORA"):
        # Solo simulaciones locales sobre una copia de los datos: nunca en GitHub ni sobre
        # data/ real, donde sobrescribiría el pronóstico publicado.
        if os.environ.get("GITHUB_ACTIONS") or not os.environ.get("PULSO_DATA_DIR"):
            sys.exit("::error::PULSO_AHORA solo se admite en local y con PULSO_DATA_DIR "
                     "apuntando a una copia de los datos.")
        simulada = datetime.fromisoformat(os.environ["PULSO_AHORA"]).astimezone(MADRID)
        _DESFASE = simulada - datetime.now(MADRID)
    modo = sys.argv[1] if len(sys.argv) > 1 else "diario"
    {"diario": diario, "ensayo": ensayo}[modo]()
