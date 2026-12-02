# Metodología

Este documento describe con detalle cómo se construye el pronóstico, cómo se evalúa y qué limitaciones tiene. Las cifras proceden de `data/outputs/backtest_summary.csv` y `data/outputs/backtest_metadata.json`, de la comparación con y sin meteorología (sección 6.4) y de la configuración de los modelos en `src/pulso/models/params.json`.

## 1. Problema

Predecir el precio horario del mercado diario español (OMIE, €/MWh) para los horizontes D+2 a D+7, medido desde una ejecución diaria a las 14:00 (hora de Madrid) del día D. El día D+1 no se modela como objetivo: a esa hora suele estar publicado por OMIE y se muestra tal cual.

Cada ejecución D genera 6 días × 24 horas (en días de cambio de hora, 23 o 25) de predicciones.

El modelo principal incorpora previsiones meteorológicas de viento, radiación solar y temperatura, según la regla de disponibilidad de la sección 2.4.

## 2. Datos y regla de disponibilidad

### 2.1 Fuentes

| Serie | Fuente | Resolución | Uso |
|---|---|---|---|
| Precio spot | OMIE, mercado diario (fichero `marginalpdbc`) | Horaria hasta septiembre de 2025; cuartos de hora desde el 1-oct-2025, agregados a hora | Objetivo y lags de precio |
| Demanda peninsular | REData (Red Eléctrica) | Horaria | Variables de demanda con retraso |
| PVPC | REData (Red Eléctrica) | Horaria, desde el 1-jun-2021 | Reservado para la fase de PVPC estimado |
| Meteorología | Open-Meteo, API Previous Runs, modelo ECMWF IFS 0,25° | Horaria; se usa la corrida de las 00 UTC | Variables meteorológicas del modelo principal |

Más detalle en [fuentes.md](fuentes.md).

### 2.2 Hora de publicación

Cada fila de datos lleva `published_utc`, el instante en que el dato estaba disponible. El motor solo entrega a los modelos las filas con `published_utc <= cutoff_utc`.

| Fuente | Regla usada | Motivo |
|---|---|---|
| OMIE | 13:00 de Madrid del día anterior a la entrega | Publicación de la casación del mercado diario |
| PVPC | 20:15 de Madrid del día anterior a la entrega | Publicación de REE |
| Demanda | 00:00 de Madrid del sexto día posterior a la entrega | Retraso medido de unos 5 días; regla conservadora |
| Meteorología | Corrida de las 00 UTC del día de emisión, más 8 horas | Margen de publicación de 8 horas; ver sección 2.4 |

Si el dato se descargó antes de la hora de la regla, se usa la hora real de descarga como cota de publicación (`published_estimated = False`). En otro caso se usa la regla y se marca `published_estimated = True`. El detalle está en `src/pulso/ingest/meta.py`.

### 2.3 Corte as-of

Para cada fecha de ejecución D, el corte es `D 14:00 Europe/Madrid` convertido a UTC. La vista de datos se obtiene filtrando cada conjunto por `published_utc`. Esto implica que:

- Las variables de una fila de entrenamiento (fecha D, horizonte h, hora) se construyen con la vista de **su propio** corte, no con la del corte actual.
- Las etiquetas aún no publicadas en el corte se purgan (`y` queda vacío y la fila no se usa para entrenar).
- Los días completos solo se consideran disponibles cuando todas sus horas están publicadas.

El motor valida que las predicciones tengan exactamente las horas esperadas, sin duplicados, sin NaN y con cuantiles no cruzados. La prueba `tests/test_antifuga.py` comprueba que no hay fuga de información (con filas trampa publicadas después del corte).

### 2.4 Meteorología: qué corrida se usa

Las variables meteorológicas proceden de la API Previous Runs de Open-Meteo, con el modelo ECMWF IFS 0,25° fijo (no se usa la opción `best_match`, que puede cambiar de modelo con el tiempo). Esta API guarda lo que predijo cada corrida del modelo para cada hora, según la antelación (lead) de la predicción. El histórico disponible para este modelo empieza en marzo de 2024.

Para el corte de la fecha de ejecución D a las 14:00 (hora de Madrid):

1. **Solo cuenta la corrida de las 00 UTC del día D.** Se supone un margen de publicación de 8 horas, así que las corridas posteriores no están disponibles en el corte.
2. **Para cada hora objetivo T**, se usa el menor lead N (de 1 a 7 días) tal que T − N días no es posterior a esa corrida. Si ningún lead cumple la condición, el valor queda vacío.

Consecuencias:

- D+2 a D+6 disponen de previsión meteorológica.
- D+7 prácticamente no dispone de previsión: exigiría usar una previsión emitida hace 8 días, que no se considera.

Otras reglas de la ingesta:

- Open-Meteo rellena con la última corrida disponible las horas futuras que todavía no existen en Previous Runs. La ingesta descarta esas filas (inicio de la corrida más 8 horas posterior al momento de descarga) y las vuelve a descargar más tarde, cuando ya están publicadas.
- Las variables de cada fila son medias horarias regionales y medias diarias del día objetivo, junto con el lead utilizado.
- Las filas de entrenamiento anteriores a marzo de 2024 no tienen variables meteorológicas. LightGBM gestiona esos valores ausentes de forma nativa.

Puntos utilizados (`src/pulso/config.py`):

| Variable | Puntos |
|---|---|
| Viento a 100 m | Burgos, Galicia, Zaragoza |
| Radiación solar (onda corta) | Sevilla, Ciudad Real, Badajoz |
| Temperatura a 2 m | Madrid, Barcelona |

## 3. Modelos

### 3.1 Referencias

- **Referencia de persistencia** (`persistence_last_day`): para cada hora, el valor de la misma hora local del último día completo publicado en el corte. Es la referencia que se usa para calcular la mejora (skill).
- **Referencia semanal** (`lag7_weekly`): para cada hora, el valor de la misma hora local de la semana anterior. Si falta, busca hasta ocho semanas atrás.

Ambas trabajan con la hora de reloj de Madrid, de modo que el patrón diario no se desplaza en los cambios de hora.

### 3.2 LightGBM directo (`lgbm_direct`, modelo principal)

- Un conjunto de tres regresores por horizonte (D+2..D+7): P50 con objetivo L1 (`yhat`), y P10 y P90 con objetivo cuantílico.
- Variables: solo columnas `f_*` construidas por corte original (lags de la misma hora, resúmenes de los últimos siete días completos publicados, calendario, festivos nacionales y puentes, demanda con retraso) y, en el modelo principal, variables meteorológicas por corte (sección 2.4).
- Semilla fija (42). Reentreno cada 28 días desde el inicio del periodo de evaluación, con ventana creciente.
- Hiperparámetros congelados (ver sección 5). Son los mismos en la versión sin meteorología y en la versión con meteorología.

| Parámetro | Valor |
|---|---|
| `n_estimators` | 150 |
| `learning_rate` | 0,05 |
| `num_leaves` | 4 |
| `min_child_samples` | 300 |
| `subsample` / `subsample_freq` | 0,8 / 1 |
| `colsample_bytree` | 0,8 |
| `reg_lambda` | 30,0 |
| `train_window_days` | `null` (ventana creciente) |

### 3.3 LASSO autorregresivo (`lasso_ar`)

Inspirado en LEAR (Lago et al., Applied Energy, 2021), pero adaptado al horizonte D+2..D+7 y no es una reproducción de LEAR. Se entrenan 6 × 24 regresiones lineales con penalización L1 (una por horizonte y hora de reloj), sobre las mismas variables `f_*`, sin variables meteorológicas. Los nulos se imputan con la mediana de entrenamiento y las variables se estandarizan antes del ajuste.

| Parámetro | Valor |
|---|---|
| `alpha` | 0,5 |
| `asinh_target` | `false` |
| `train_window_days` | 730 |

No tiene cuantiles: solo produce `yhat`.

## 4. Intervalo P10–P90 y calibración

El intervalo se calibra con **calibración conformal de cuantiles** (CQR; Romano, Patterson y Candès, 2019), por horizonte:

1. Se reservan las últimas 56 fechas de ejecución con etiqueta publicada como conjunto de calibración. Los objetivos de entrenamiento son anteriores a esa reserva.
2. Se entrenan P10 y P90 con las filas de entrenamiento y se calcula la puntuación de conformidad `max(P10 − y, y − P90)` en la reserva.
3. Se toma el cuantil corregido de orden `ceil((n + 1) · 0,8) / n` y ese valor se suma y resta a P10 y P90.
4. Se reentrena el modelo final con todos los datos disponibles y se aplica el ajuste en la predicción.

Si un horizonte tiene menos de 200 filas de entrenamiento o de calibración, el ajuste es 0 (sin calibración). El P50 no se modifica; si el intervalo no contiene al P50 tras el ajuste, se amplía para contenerlo.

Cobertura nominal: 80 %.

## 5. Ajuste de hiperparámetros

El ajuste se hace **una sola vez**, con datos anteriores al periodo de evaluación (`src/pulso/models/tuning.py`):

- Cuatro bloques de ocho semanas, uno por estación, entre diciembre de 2024 y octubre de 2025. En cada bloque se reentrena al inicio y cada 28 días, solo con datos publicados en ese corte.
- Criterio: MAE medio de D+2 a D+7, promediado sobre los cuatro bloques (menor es mejor).
- Búsqueda pequeña: 14 configuraciones para LightGBM y 6 para LASSO-AR.
- El resultado se guarda en `params.json` con la marca `frozen: true`. Volver a ejecutar `python -m pulso.models.tuning` sobrescribe ese fichero y cambia el backtest, por lo que debe hacerse solo como decisión explícita.

Resultados del ajuste en los bloques de entrenamiento (no en el periodo de evaluación). Corresponden a la versión sin meteorología:

| Modelo | MAE medio en bloques | Mejora frente a persistencia en bloques |
|---|---:|---:|
| Referencia de persistencia | 31,5 | 0,0 % |
| LightGBM | 26,2 | 16,9 % |
| LASSO-AR | 26,2 | 16,7 % |

En los mismos bloques, la cobertura P10–P90 fue del 74,7 % sin calibración y del 77,6 % con calibración conformal.

## 6. Evaluación walk-forward y métricas

Configuración del backtest (`data/outputs/backtest_metadata.json`):

- Periodo de fechas de ejecución: 25-nov-2025 a 24-nov-2026 (365 días).
- Horizontes: 2 a 7. Corte: 14:00 Europe/Madrid. Reentreno cada 28 días.
- Modelos: `lag7_weekly`, `persistence_last_day`, `lgbm_direct` (con y sin meteorología) y `lasso_ar`.
- Commit de código registrado en los metadatos.

Métricas (`src/pulso/backtest/metrics.py`):

- **MAE** y **RMSE** en €/MWh.
- **Pinball loss** para P10, P50 y P90 (el de P50 es la mitad del MAE).
- **Cobertura P10–P90**: fracción de observaciones dentro del intervalo.
- **Mejora (skill)** = 1 − MAE_modelo / MAE_persistencia. Un valor de 0,176 equivale a un 17,6 % menos de error.

Todas las predicciones de un modelo se comparan con las mismas observaciones. Como cada horizonte tiene el mismo número de predicciones (8.760), la media de los MAE por horizonte coincide con el MAE global.

### 6.1 Resultados globales

| Modelo | MAE | RMSE | Cobertura P10–P90 | Mejora frente a persistencia |
|---|---:|---:|---:|---:|
| Referencia de persistencia | 30,8 | 46,3 | — | 0,0 % |
| Referencia semanal | 32,8 | 48,0 | — | −6,4 % |
| LASSO-AR (sin meteorología) | 28,5 | 38,2 | — | 7,5 % |
| LightGBM sin meteorología (P50) | 27,8 | 38,9 | 73,0 % | 9,8 % |
| LightGBM con meteorología (P50, principal) | 25,4 | 35,9 | 73,8 % | 17,6 % |


### 6.2 Resultados mensuales (MAE, €/MWh), modelo sin meteorología

Noviembre de 2025 y diciembre de 2026 son meses parciales: la evaluación empieza el 25-nov-2025 y el último día objetivo de diciembre de 2026 es el 1 de diciembre, el único alcanzado por las últimas fechas de ejecución.

| Mes | Persistencia | LightGBM | Mejora LightGBM | Cobertura LightGBM |
|---|---:|---:|---:|---:|
| 2025-11 (parcial) | 19,3 | 22,8 | −18,2 % | 91,7 % |
| 2025-12 | 25,4 | 18,1 | 28,6 % | 91,1 % |
| 2026-01 | 28,1 | 31,7 | −13,0 % | 59,8 % |
| 2026-02 | 12,3 | 18,5 | −50,3 % | 49,3 % |
| 2026-03 | 33,0 | 34,3 | −3,9 % | 74,0 % |
| 2026-04 | 19,4 | 15,4 | 20,8 % | 93,1 % |
| 2026-05 | 20,7 | 15,2 | 26,3 % | 81,8 % |
| 2026-06 | 22,1 | 18,0 | 18,8 % | 68,8 % |
| 2026-07 | 32,5 | 29,0 | 10,8 % | 58,7 % |
| 2026-08 | 23,7 | 20,8 | 12,1 % | 92,2 % |
| 2026-09 | 35,3 | 28,9 | 18,1 % | 81,9 % |
| 2026-10 | 52,4 | 43,3 | 17,3 % | 62,6 % |
| 2026-11 | 65,3 | 61,0 | 6,6 % | 58,9 % |
| 2026-12 (parcial, 1 día) | 116,2 | 75,1 | 35,4 % | 75,0 % |

El error medio del modelo sin meteorología varía mucho entre meses (de 15 a 61 €/MWh, sin contar diciembre de 2026). Las mejoras no son uniformes: en noviembre de 2025 y en enero, febrero y marzo de 2026, el modelo queda por detrás de la persistencia.

### 6.3 Resultados por hora del día, modelo sin meteorología

Frente a la persistencia, LightGBM no mejora en las horas 23 y 0 (variación de −1,3 % y −0,6 %). Las mayores mejoras se concentran entre las 7 y las 10 de la mañana, con mejoras de entre el 17 % y el 22 %.

### 6.4 Ablación: con y sin meteorología

Comparación con las mismas fechas de ejecución, la misma ventana de entrenamiento y los mismos hiperparámetros. La única diferencia entre ambas versiones son las variables meteorológicas. MAE en €/MWh:

| Horizonte | Persistencia | Sin meteorología | Con meteorología | Mejora frente a sin meteorología | Mejora frente a persistencia |
|---|---:|---:|---:|---:|---:|
| D+2 | 22,7 | 21,2 | 19,2 | 9,4 % | 15,4 % |
| D+3 | 28,9 | 25,8 | 22,5 | 12,8 % | 22,1 % |
| D+4 | 30,7 | 28,2 | 25,2 | 10,6 % | 17,9 % |
| D+5 | 33,2 | 29,7 | 26,6 | 10,4 % | 19,9 % |
| D+6 | 34,8 | 30,7 | 27,8 | 9,4 % | 20,1 % |
| D+7 | 34,5 | 31,0 | 30,9 | 0,3 % | 10,4 % |
| **Media D+2..D+7** | **30,8** | **27,8** | **25,4** | **8,6 %** | **17,6 %** |

Referencias adicionales del mismo periodo, por horizonte (D+2..D+7): LASSO-AR 22,0 / 26,7 / 28,8 / 30,2 / 31,1 / 32,0 (media 28,5); referencia semanal entre 32,4 y 33,0 (media 32,8).

Lectura de los resultados:

- La versión con meteorología supera a la versión sin meteorología en torno al 65 % de los días de D+2 a D+6.
- La mejora en D+7 (0,3 %) es coherente con la regla de la sección 2.4: no hay previsión meteorológica útil para ese horizonte.
- La cobertura P10–P90 de la versión con meteorología está entre el 71 % y el 77 % según el horizonte, frente al 80 % nominal.
- Las predicciones de la versión sin meteorología son idénticas bit a bit a las del backtest anterior, lo que confirma que la ablación no altera la línea base.

## 7. Cobertura del intervalo

La cobertura de LightGBM sin meteorología en el periodo de evaluación es del 73,0 %, por debajo del 80 % nominal. Por horizonte estaba entre el 71,4 % (D+6) y el 75,8 % (D+2). Mensualmente oscila entre el 49,3 % (feb-2026) y el 93,1 % (abr-2026).

La versión con meteorología tiene una cobertura por horizonte entre el 71 % y el 77 %, también por debajo del nominal.

La calibración conformal usa solo datos anteriores a cada corte de la reserva, pero el intervalo no se recalibra de forma continua. Una recalibración rodante es una mejora pendiente.

## 8. Limitaciones

1. **Historial meteorológico corto.** Las corridas usadas empiezan en marzo de 2024. El periodo de entrenamiento con meteorología es de unos 20 meses antes del periodo de evaluación, y las filas anteriores no tienen variables meteorológicas.
2. **Puntos fijos, no agregados nacionales.** Las variables son medias de puntos representativos, no la generación eólica y solar ponderada del sistema. Esto puede limitar la captura del efecto de las renovables en el precio.
3. **D+7 sin meteorología útil.** La regla de disponibilidad no proporciona previsiones para ese horizonte (sección 2.4).
4. **Cobertura por debajo del nominal.** Los intervalos P10–P90 son algo estrechos para el periodo evaluado (sección 7).
5. **Mejora variable.** La mejora sobre la persistencia depende del mes y de la hora. Los desgloses de las secciones 6.2 y 6.3 corresponden al modelo sin meteorología.
6. **Sesgo de selección no cuantificado.** La configuración final se eligió con bloques anteriores al periodo de evaluación. Sin embargo, el diseño del proyecto ha pasado por más de una iteración con ese periodo a la vista, y ese proceso puede haber influido en las decisiones de diseño. Las cifras deben leerse como estimación orientativa, no como una garantía de rendimiento futuro.
7. **Solo mercado diario.** No se modelan el intradiario, los servicios de ajuste ni la parte regulada del PVPC.
8. **Publicación estimada.** En el histórico, la hora de publicación se estima con reglas. Si la regla difiere de la publicación real, la disponibilidad de algún dato puede ser distinta de la simulada.
9. **Un solo año de evaluación.** El periodo cubre un año, con una sola secuencia de condiciones de mercado.
10. **Revisiones de datos.** Si OMIE, REE u Open-Meteo revisan datos ya publicados, el backtest usa la última versión guardada en `data/`; no reconstruye el historial de revisiones.

## 9. Referencias

- Romano, Y., Patterson, E. y Candès, E. (2019). *Conformalized Quantile Regression*. NeurIPS.
- Lago, J., Marcjasz, G., De Schutter, B. y Weron, R. (2021). Forecasting day-ahead electricity prices: A review of state-of-the-art algorithms, best practices and an open-access benchmark. *Applied Energy*, 293, 116983. Origen del modelo LEAR y del paquete `epftoolbox`.
- Documentación de LightGBM: https://lightgbm.readthedocs.io
- Open-Meteo, API Previous Runs: https://open-meteo.com

## 10. Reproducir el backtest

Ver la sección «Cómo reproducir» del [README](../README.md).
