# Metodología

Este documento describe con detalle cómo se construye el pronóstico, cómo se evalúa y qué limitaciones tiene. Las cifras proceden de `data/outputs/backtest_summary.csv` y `data/outputs/backtest_metadata.json`, y la configuración de los modelos de `src/pulso/models/params.json`.

## 1. Problema

Predecir el precio horario del mercado diario español (OMIE, €/MWh) para los horizontes D+2 a D+7, medido desde una ejecución diaria a las 14:00 (hora de Madrid) del día D. El día D+1 no se modela como objetivo: a esa hora suele estar publicado por OMIE y se muestra tal cual.

Cada ejecución D genera 6 días × 24 horas (en días de cambio de hora, 23 o 25) de predicciones.

## 2. Datos y regla de disponibilidad

### 2.1 Fuentes

| Serie | Fuente | Resolución | Uso |
|---|---|---|---|
| Precio spot | OMIE, mercado diario (fichero `marginalpdbc`) | Horaria hasta septiembre de 2025; cuartos de hora desde el 1-oct-2025, agregados a hora | Objetivo y lags de precio |
| Demanda peninsular | REData (Red Eléctrica) | Horaria | Variables de demanda con retraso |
| PVPC | REData (Red Eléctrica) | Horaria, desde el 1-jun-2021 | Reservado para la fase de PVPC estimado |

Más detalle en [fuentes.md](fuentes.md).

### 2.2 Hora de publicación

Cada fila de datos lleva `published_utc`, el instante en que el dato estaba disponible. El motor solo entrega a los modelos las filas con `published_utc <= cutoff_utc`.

| Fuente | Regla usada | Motivo |
|---|---|---|
| OMIE | 13:00 de Madrid del día anterior a la entrega | Publicación de la casación del mercado diario |
| PVPC | 20:15 de Madrid del día anterior a la entrega | Publicación de REE |
| Demanda | 00:00 de Madrid del sexto día posterior a la entrega | Retraso medido de unos 5 días; regla conservadora |

Si el dato se descargó antes de la hora de la regla, se usa la hora real de descarga como cota de publicación (`published_estimated = False`). En otro caso se usa la regla y se marca `published_estimated = True`. El detalle está en `src/pulso/ingest/meta.py`.

### 2.3 Corte as-of

Para cada fecha de ejecución D, el corte es `D 14:00 Europe/Madrid` convertido a UTC. La vista de datos se obtiene filtrando cada conjunto por `published_utc`. Esto implica que:

- Las variables de una fila de entrenamiento (fecha D, horizonte h, hora) se construyen con la vista de **su propio** corte, no con la del corte actual.
- Las etiquetas aún no publicadas en el corte se purgan (`y` queda vacío y la fila no se usa para entrenar).
- Los días completos solo se consideran disponibles cuando todas sus horas están publicadas.

El motor valida que las predicciones tengan exactamente las horas esperadas, sin duplicados, sin NaN y con cuantiles no cruzados. La prueba `tests/test_antifuga.py` comprueba que no hay fuga de información (con filas trampa publicadas después del corte).

## 3. Modelos

### 3.1 Referencias

- **Referencia de persistencia** (`persistence_last_day`): para cada hora, el valor de la misma hora local del último día completo publicado en el corte. Es la referencia que se usa para calcular la mejora (skill).
- **Referencia semanal** (`lag7_weekly`): para cada hora, el valor de la misma hora local de la semana anterior. Si falta, busca hasta ocho semanas atrás.

Ambas trabajan con la hora de reloj de Madrid, de modo que el patrón diario no se desplaza en los cambios de hora.

### 3.2 LightGBM directo (`lgbm_direct`, modelo principal)

- Un conjunto de tres regresores por horizonte (D+2..D+7): P50 con objetivo L1 (`yhat`), y P10 y P90 con objetivo cuantílico.
- Variables: solo columnas `f_*` construidas por corte original (lags de la misma hora, resúmenes de los últimos siete días completos publicados, calendario, festivos nacionales y puentes, demanda con retraso).
- Semilla fija (42). Reentreno cada 28 días desde el inicio del periodo de evaluación, con ventana creciente.
- Hiperparámetros congelados (ver sección 5):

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

Inspirado en LEAR (Lago et al., Applied Energy, 2021), pero adaptado al horizonte D+2..D+7 y no es una reproducción de LEAR. Se entrenan 6 × 24 regresiones lineales con penalización L1 (una por horizonte y hora de reloj), sobre las mismas variables `f_*`. Los nulos se imputan con la mediana de entrenamiento y las variables se estandarizan antes del ajuste.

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

Resultados del ajuste en los bloques de entrenamiento (no en el periodo de evaluación):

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
- Modelos: `lag7_weekly`, `persistence_last_day`, `lgbm_direct`, `lasso_ar`.
- Commit de código registrado en los metadatos.

Métricas (`src/pulso/backtest/metrics.py`):

- **MAE** y **RMSE** en €/MWh.
- **Pinball loss** para P10, P50 y P90 (el de P50 es la mitad del MAE).
- **Cobertura P10–P90**: fracción de observaciones dentro del intervalo.
- **Mejora (skill)** = 1 − MAE_modelo / MAE_persistencia. Un valor de 0,098 equivale a un 9,8 % menos de error.

Todas las predicciones de un modelo se comparan con las mismas observaciones. Como cada horizonte tiene el mismo número de predicciones (8.760), la media de los MAE por horizonte coincide con el MAE global.

### 6.1 Resultados globales

| Modelo | MAE | RMSE | Cobertura P10–P90 | Mejora frente a persistencia |
|---|---:|---:|---:|---:|
| Referencia de persistencia | 30,8 | 46,3 | — | 0,0 % |
| Referencia semanal | 32,8 | 48,0 | — | −6,4 % |
| LASSO-AR | 28,5 | 38,2 | — | 7,5 % |
| LightGBM (P50) | 27,8 | 38,9 | 73,0 % | 9,8 % |

### 6.2 Resultados mensuales (MAE, €/MWh)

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

El error medio del modelo principal varía mucho entre meses (de 15 a 61 €/MWh, sin contar diciembre de 2026). Las mejoras no son uniformes: en noviembre de 2025 y en enero, febrero y marzo de 2026, el modelo queda por detrás de la persistencia.

### 6.3 Resultados por hora del día

Frente a la persistencia, LightGBM no mejora en las horas 23 y 0 (variación de −1,3 % y −0,6 %). Las mayores mejoras se concentran entre las 7 y las 10 de la mañana, con mejoras de entre el 17 % y el 22 %.

## 7. Cobertura del intervalo

La cobertura de LightGBM en el periodo de evaluación es del 73,0 %, por debajo del 80 % nominal. Por horizonte está entre el 71,4 % (D+6) y el 75,8 % (D+2). Mensualmente oscila entre el 49,3 % (feb-2026) y el 93,1 % (abr-2026).

La calibración conformal usa solo datos anteriores a cada corte de la reserva, pero el intervalo no se recalibra de forma continua. Una recalibración rodante es una mejora pendiente.

## 8. Limitaciones

1. **Sin meteorología.** Viento, radiación solar y temperatura son determinantes del precio. Su ausencia limita la precisión, sobre todo en días con alta generación renovable.
2. **Cobertura por debajo del nominal.** Los intervalos P10–P90 son algo estrechos para el periodo evaluado (sección 7).
3. **Mejora variable.** La mejora sobre la persistencia depende del mes y de la hora. Hay meses y horas en los que el modelo no la supera.
4. **Sesgo de selección no cuantificado.** La configuración final se eligió con bloques anteriores al periodo de evaluación. Sin embargo, el diseño del proyecto ha pasado por más de una iteración con ese periodo a la vista, y ese proceso puede haber influido en las decisiones de diseño. Las cifras deben leerse como estimación orientativa, no como una garantía de rendimiento futuro.
5. **Solo mercado diario.** No se modelan el intradiario, los servicios de ajuste ni la parte regulada del PVPC.
6. **Publicación estimada.** En el histórico, la hora de publicación se estima con reglas. Si la regla difiere de la publicación real, la disponibilidad de algún dato puede ser distinta de la simulada.
7. **Un solo año de evaluación.** El periodo cubre un año, con una sola secuencia de condiciones de mercado.
8. **Revisiones de datos.** Si OMIE o REE revisan datos ya publicados, el backtest usa la última versión guardada en `data/`; no reconstruye el historial de revisiones.

## 9. Referencias

- Romano, Y., Patterson, E. y Candès, E. (2019). *Conformalized Quantile Regression*. NeurIPS.
- Lago, J., Marcjasz, G., De Schutter, B. y Weron, R. (2021). Forecasting day-ahead electricity prices: A review of state-of-the-art algorithms, best practices and an open-access benchmark. *Applied Energy*, 293, 116983. Origen del modelo LEAR y del paquete `epftoolbox`.
- Documentación de LightGBM: https://lightgbm.readthedocs.io

## 10. Reproducir el backtest

Ver la sección «Cómo reproducir» del [README](../README.md).
