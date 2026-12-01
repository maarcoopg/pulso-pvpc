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

## 3. Atribuciones

Los datos pertenecen a sus titulares: OMIE y Red Eléctrica de España. Se usan según sus condiciones de uso vigentes, que conviene consultar antes de reutilizar o redistribuir los datos. Este proyecto no está afiliado a OMIE ni a Red Eléctrica de España ni cuenta con su respaldo.

Las peticiones HTTP identifican al proyecto con la cabecera `User-Agent: pulso-pvpc/0.1 (open-data forecasting project)`.

## 4. Aviso sobre el uso de los datos y de los resultados

- **No es una factura.** El PVPC que aparece en una factura incluye peajes, cargos, impuestos y una parte ligada a futuros. Este proyecto muestra precios del mercado mayorista (OMIE), no el importe final.
- **Unidades.** Los precios se expresan en €/MWh. Por ejemplo, 100 €/MWh equivalen a 0,10 €/kWh.
- **No es asesoramiento.** Los pronósticos son estimaciones estadísticas con errores documentados (ver [metodologia.md](metodologia.md)). No deben usarse como base única para contratar, cambiar de tarifa ni tomar decisiones de consumo o inversión.
- **Datos históricos y revisiones.** Las fechas de publicación del histórico son estimadas. Los resultados pueden cambiar si OMIE o REE revisan sus datos.

## 5. Fuentes previstas

La hoja de ruta incluye incorporar previsiones meteorológicas. Su fuente no está definida en el código actual y se documentará cuando se incorpore.
