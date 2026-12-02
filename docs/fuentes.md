# Fuentes de datos y atribuciones

Este documento enumera las fuentes de datos que usa el proyecto, cómo se obtienen y qué avisos conviene tener en cuenta. Los nombres de endpoints y códigos proceden de `src/pulso/config.py` y de `src/pulso/ingest/`.

## 1. OMIE: Operador del Mercado Ibérico de Energía

- **Web:** https://www.omie.es
- **Qué se usa:** precios marginales del mercado diario (ficheros `marginalpdbc`), un fichero por día de entrega.
- **Cómo se obtiene:** descarga desde `https://www.omie.es/es/file-download` con los parámetros `parents=marginalpdbc` y el nombre del fichero del día.
- **Resolución:** horaria hasta el 30-sep-2025; cuartos de hora desde el 1-oct-2025. El proyecto guarda la resolución original y una serie agregada a hora (`data/processed/spot_hourly`).
- **Publicación:** la regla usada asume que el mercado diario del día D+1 está publicado a las 13:00 (hora de Madrid) del día D. Si OMIE todavía no ha publicado un día, la descarga devuelve HTML en lugar de fichero y el día se trata como «no publicado».
- **Correcciones:** cuando OMIE corrige un día, lo republica con sufijo (`.2`, `.3`…). El proyecto usa la versión vigente en cada descarga.

## 2. REData: Red Eléctrica de España

- **Web de datos:** https://www.ree.es/es/datos/apidatos
- **API base:** `https://apidatos.ree.es/es/datos`
- **Qué se usa:**
  - **Demanda peninsular horaria** (evolución de la demanda), con el identificador del sistema peninsular `8741`.
  - **PVPC** horario (precio voluntario para el pequeño consumidor, tarifa 2.0TD), desde el 1-jun-2021.
- **Publicación:** la demanda no es en tiempo real. Medido el 1-dic-2026, el último día disponible tenía un retraso de unos cinco días. El proyecto considera publicado un día el sexto día posterior a su entrega, a las 00:00 (hora de Madrid), que es una regla conservadora.
- **Solapamiento:** la ingesta vuelve a pedir los últimos tres días para recoger revisiones.

## 3. Open-Meteo: previsiones meteorológicas históricas

- **Web:** https://open-meteo.com
- **API:** Previous Runs, `https://previous-runs-api.open-meteo.com/v1/forecast`. Devuelve, para cada hora, lo que predijo el modelo en cada corrida anterior, según la antelación de la predicción (lead).
- **Modelo:** ECMWF IFS 0,25° (`ecmwf_ifs025`), fijo. No se usa la opción `best_match`, que puede cambiar de modelo con el tiempo.
- **Histórico:** disponible desde marzo de 2024 en esta API para este modelo.
- **Variables:** viento a 100 m (`wind_speed_100m`), radiación solar de onda corta (`shortwave_radiation`) y temperatura a 2 m (`temperature_2m`).
- **Puntos:** coordenadas representativas, no agregados nacionales.

| Variable | Puntos |
|---|---|
| Viento a 100 m | Burgos, Galicia, Zaragoza |
| Radiación solar | Sevilla, Ciudad Real, Badajoz |
| Temperatura a 2 m | Madrid, Barcelona |

- **Corrida usada:** solo la corrida de las 00 UTC del día de corte, con un margen de publicación de 8 horas. La regla completa, con los leads utilizados, está en [metodologia.md](metodologia.md#24-meteorología-qué-corrida-se-usa).
- **Licencia:** los datos de Open-Meteo se publican bajo CC BY 4.0. Atribución usada en la web y en este proyecto: «Weather data by Open-Meteo.com», con enlace a https://open-meteo.com.
- **Datos de modelo:** los datos del modelo ECMWF son datos abiertos del Centro Europeo de Previsiones Meteorológicas a Plazo Medio (https://www.ecmwf.int). Consultar sus condiciones de uso antes de reutilizarlos.

## 4. Atribuciones

Los datos pertenecen a sus titulares: OMIE, Red Eléctrica de España, Open-Meteo y ECMWF. Se usan según sus condiciones de uso vigentes, que conviene consultar antes de reutilizar o redistribuir los datos. Este proyecto no está afiliado a OMIE, a Red Eléctrica de España ni a Open-Meteo, ni cuenta con su respaldo.

Las peticiones HTTP identifican al proyecto con la cabecera `User-Agent: pulso-pvpc/0.1 (open-data forecasting project)`.

## 5. Aviso sobre el uso de los datos y de los resultados

- **No es una factura.** El PVPC que aparece en una factura incluye peajes, cargos, impuestos y una parte ligada a futuros. Este proyecto muestra precios del mercado mayorista (OMIE), no el importe final.
- **Unidades.** Los precios se expresan en €/MWh. Por ejemplo, 100 €/MWh equivalen a 0,10 €/kWh.
- **No es asesoramiento.** Los pronósticos son estimaciones estadísticas con errores documentados (ver [metodologia.md](metodologia.md)). No deben usarse como base única para contratar, cambiar de tarifa ni tomar decisiones de consumo o inversión.
- **Datos históricos y revisiones.** Las fechas de publicación del histórico son estimadas. Los resultados pueden cambiar si OMIE, REE u Open-Meteo revisan sus datos.
- **Meteorología de previsión.** Las variables meteorológicas son las previsiones que el modelo emitió en su día, no observaciones reales. Se usan tal como estaban disponibles en cada corte.
