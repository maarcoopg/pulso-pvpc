# Pulso PVPC

Pronóstico del precio horario de la electricidad en España (mercado diario de OMIE) a 2–7 días vista, con un backtest walk-forward de un año completo que solo usa los datos publicados en el momento de cada pronóstico. El modelo incorpora previsiones meteorológicas tal como estaban disponibles en cada corte.

**Demo:** https://pulso-pvpc.netlify.app

![Vista de escritorio de la web Pulso PVPC](docs/img/escritorio.png)

## Resultado principal

El modelo principal (LightGBM directo, un modelo por horizonte, con variables meteorológicas) reduce un **17,6 %** el error absoluto medio (MAE) frente a la referencia de persistencia, con la media de los horizontes D+2 a D+7. Frente a la misma configuración sin meteorología, la reducción es del 8,6 %. La evaluación cubre 365 días de fechas de ejecución (del 25-nov-2025 al 24-nov-2026), es decir, 52.560 predicciones (fecha de ejecución × horizonte × hora).

MAE en €/MWh por horizonte (menor es mejor), desde `data/outputs/` y la comparación de la [metodología](docs/metodologia.md#64-ablación-con-y-sin-meteorología):

| Horizonte | Referencia de persistencia | Referencia semanal | LASSO-AR (sin meteorología) | LightGBM sin meteorología | LightGBM con meteorología (principal) |
|---|---:|---:|---:|---:|---:|
| D+2 | 22,7 | 32,4 | 22,0 | 21,2 | **19,2** |
| D+3 | 28,9 | 32,6 | 26,7 | 25,8 | **22,5** |
| D+4 | 30,7 | 32,7 | 28,8 | 28,2 | **25,2** |
| D+5 | 33,2 | 33,0 | 30,2 | 29,7 | **26,6** |
| D+6 | 34,8 | 33,0 | 31,1 | 30,7 | **27,8** |
| D+7 | 34,5 | 32,9 | 32,0 | 31,0 | **30,9** |
| **Media D+2..D+7** | 30,8 | 32,8 | 28,5 | 27,8 | **25,4** |
| Mejora frente a persistencia | 0,0 % | −6,4 % | 7,5 % | 9,8 % | **17,6 %** |

En D+7 apenas hay previsión meteorológica disponible con la regla de corte (ver [metodología, sección 2.4](docs/metodologia.md#24-meteorología-qué-corrida-se-usa)), por lo que el resultado de ese horizonte es prácticamente el del modelo sin meteorología.

La cobertura observada del intervalo P10–P90 del modelo principal está entre el 71 % y el 77 % según el horizonte, frente al 80 % nominal. Ver [Limitaciones](#limitaciones).

## Qué predice y qué no

- **Predice:** el precio horario del mercado diario español (OMIE, en €/MWh) de D+2 a D+7, con intervalo P10–P90. Usa precios, demanda, calendario y, en el modelo principal, viento a 100 m, radiación solar y temperatura en puntos representativos de España.
- **Estima el PVPC:** a partir del precio predicho, con un mapa lineal por periodo tarifario 2.0TD (ver [PVPC estimado y calculadora de ahorro](#pvpc-estimado-y-calculadora-de-ahorro)). La estimación no es la factura ni el PVPC oficial.
- **D+1:** no se modela. Cuando OMIE tiene publicado el día siguiente completo a la hora del corte, el pronóstico lo muestra como precio publicado (`model = omie_publicado`).

## PVPC estimado y calculadora de ahorro

El PVPC es la tarifa regulada de la electricidad para el consumidor doméstico y cambia cada hora. El proyecto la estima a partir del precio mayorista previsto:

1. Para cada periodo 2.0TD (P1 punta, P2 llano, P3 valle) ajusta una relación lineal `PVPC = a + b · precio spot` por regresión robusta (Huber), usando solo los últimos 28 días de PVPC publicado en el momento del pronóstico.
2. Aplica esa relación al pronóstico del precio (P50 y, con el mismo mapa, P10 y P90) y obtiene el PVPC estimado con su intervalo.

El pronóstico diario añade las columnas `pvpc_eur_mwh`, `pvpc_p10`, `pvpc_p90` y `tariff_period`. Si el PVPC no se puede estimar, el pronóstico del precio se genera igual y queda registrado un aviso.

**Error observado.** Validación sobre el año de test (25-nov-2025 a 24-nov-2026, 52.560 predicciones), en €/MWh (MAE, menor es mejor):

| Concepto | Valor |
|---|---:|
| Mapa aplicado al precio real (suelo del método) | 15,8 |
| PVPC estimado frente al PVPC real, D+2 | 22,4 |
| D+3 | 23,4 |
| D+4 | 24,3 |
| D+5 | 25,3 |
| D+6 | 26,3 |
| D+7 | 27,7 |
| Por periodo (todos los horizontes): P1 punta | 29,0 |
| P2 llano | 26,0 |
| P3 valle | 22,7 |

El error del mapa con precio real (15,8) es el límite de este método sencillo: el PVPC incluye una componente de futuros y ajustes mensuales que no se ven en el precio diario. Detalle en la [metodología, sección 6.5](docs/metodologia.md#65-validación-del-pvpc-estimado).

**Calculadora de ahorro** (sección «02 · Calculadora de ahorro» de la web). Elige un aparato y la calculadora busca, dentro de cada día, el bloque contiguo de horas más barato para su consumo:

| Preset | Energía por uso | Duración del bloque |
|---|---:|---:|
| Coche eléctrico | 40 kWh | 6 h |
| Lavadora | 1 kWh | 2 h |
| Lavavajillas | 1,2 kWh | 2 h |
| Bomba de calor / ACS | 3 kWh | 3 h |
| Personalizado | a elegir (por defecto 5 kWh y 3 h) | a elegir |

- El coste se compara con la media del día y con el bloque más caro del mismo día.
- Coste del término de energía: kWh × precio / 1.000, más impuesto eléctrico (5,11 %) e IVA (21 %) cuando el precio es el PVPC estimado. No incluye el término de potencia ni otros cargos.
- El resultado incluye un rango orientativo P10–P90.
- Cuando no hay PVPC estimado para esas horas, la calculadora usa el precio mayorista publicado, sin impuestos, y lo indica.
- Las horas más baratas del PVPC no siempre coinciden con las del mercado mayorista, porque los peajes cambian por periodo. Por ejemplo, el mayorista puede ser más barato al mediodía, mientras que el PVPC estimado es más barato de 01:00 a 07:00 en días laborables.

Es una estimación orientativa: no es la factura, no es una oferta comercial y no recomienda contratar ni cambiar de tarifa.

## Cómo funciona

```mermaid
flowchart LR
    A[OMIE<br/>precios del mercado diario] --> B[(data/raw<br/>resolución nativa)]
    B --> C[(data/processed/spot_hourly<br/>precio horario)]
    D[REData<br/>demanda y PVPC] --> E[(data/raw/redata_*)]
    M[Open-Meteo<br/>Previous Runs, ECMWF IFS 0,25°] --> N[(data/raw/meteo_previous_runs)]
    C --> F[Vista as-of<br/>published_utc ≤ corte]
    E --> F
    N --> F
    F --> G[Variables por corte original]
    G --> H[LightGBM P10/P50/P90<br/>LASSO-AR<br/>referencias]
    H --> I[(data/outputs)]
    I --> J[python -m pulso.site<br/>site/data/*.json]
    J --> K[Web React en Netlify<br/>web/ → site/]
```

1. `pulso-ingest` descarga los precios de OMIE, los datos de demanda y PVPC de REData y las previsiones meteorológicas de Open-Meteo, y los guarda en `data/`.
2. Cada día de ejecución D se fija un corte a las 14:00 (hora de Madrid). El motor entrega a los modelos solo los datos con `published_utc` anterior o igual al corte. Para la meteorología, se usa solo la corrida del modelo que estaba disponible en ese corte.
3. Para cada horizonte D+2..D+7 se construyen las variables con la información visible en ese corte.
4. LightGBM predice P10, P50 y P90. LASSO-AR y las dos referencias sirven de comparación.
5. Los resultados se guardan en `data/outputs/`. La web solo lee esos ficheros y nunca entrena ni descarga datos.

## Por qué es un resultado honesto

- **Corte por publicación.** Cada pronóstico usa solo lo que estaba publicado a las 14:00. Si un dato llega después, no entra. La regla está en `src/pulso/backtest/engine.py` y en `src/pulso/ingest/meta.py`.
- **Meteorología sin fuga.** Cada hora objetivo se asocia a la corrida del modelo meteorológico que existía en el corte, no a la observación posterior. La regla está en la [metodología, sección 2.4](docs/metodologia.md#24-meteorología-qué-corrida-se-usa) y la ingesta en `src/pulso/ingest/openmeteo.py`.
- **Walk-forward.** No hay validación cruzada aleatoria. El modelo se entrena con fechas anteriores a cada ejecución y se reentrena cada 28 días.
- **Ablación controlada.** La comparación con y sin meteorología usa las mismas fechas, la misma ventana de entrenamiento y los mismos hiperparámetros. La única diferencia son las variables meteorológicas.
- **Hiperparámetros elegidos con bloques anteriores al periodo de evaluación.** La búsqueda usa cuatro bloques de ocho semanas entre diciembre de 2024 y octubre de 2025, con criterio de MAE medio. La configuración queda congelada en `src/pulso/models/params.json`.
- **Intervalos calibrados.** Los cuantiles P10 y P90 se corrigen con calibración conformal (CQR) y, desde diciembre de 2026, la franja publicada se reescala cada día con el error de los últimos 7 días ya comprobados (banda adaptativa; [metodología, sección 7.1](docs/metodologia.md#71-banda-adaptativa)). En el backtest sube la cobertura del 72,7 % al 78,6 %.
- **Métricas frente a una referencia.** El resultado se expresa como mejora sobre la persistencia, no como error absoluto aislado.
- **Limitaciones declaradas.** Ver la sección siguiente. Los detalles están en [docs/metodologia.md](docs/metodologia.md).

## Limitaciones

- **Historial meteorológico corto.** Las corridas usadas empiezan en marzo de 2024, así que el periodo de entrenamiento con meteorología es de unos 20 meses antes del periodo de evaluación. Las filas anteriores a marzo de 2024 no tienen variables meteorológicas; LightGBM las trata como valores ausentes.
- **Puntos fijos, no agregados nacionales.** Las variables son medias de puntos representativos (viento en Burgos, Galicia y Zaragoza; radiación en Sevilla, Ciudad Real y Badajoz; temperatura en Madrid y Barcelona). No son la generación eólica y solar ponderada del sistema.
- **D+7 sin meteorología.** Con la regla de corte, el horizonte D+7 no dispone de previsiones útiles. Su mejora (0,3 % frente al modelo sin meteorología) es coherente con ello.
- **Cobertura por debajo del nominal.** La cobertura del intervalo P10–P90 del modelo principal está entre el 71 % y el 77 % según el horizonte, frente al 80 % nominal. La banda adaptativa la acerca al 78,6 %.
- **Mejora no uniforme.** La mejora sobre la persistencia depende del mes y de la hora. Los desgloses mensual y por hora de la [metodología](docs/metodologia.md) (secciones 6.2 y 6.3) corresponden al modelo sin meteorología. Las horas 23 y 0 tampoco mejoran la referencia en esa versión.
- **Sesgo de selección no cuantificado.** La configuración final se eligió por bloques anteriores al periodo de evaluación, pero el diseño del proyecto ha pasado por más de una iteración con ese mismo periodo a la vista. Conviene leer el 17,6 % como una estimación orientativa.
- **Solo mercado diario.** No se modelan mercados intradiarios ni servicios de ajuste.
- **PVPC estimado de nivel A.** El mapa no modela la componente de futuros del PVPC ni los ajustes mensuales, y no reconstruye las revisiones de REE. Su error (15,8 €/MWh con precio real; 22,4 a 27,7 €/MWh frente al PVPC real según el horizonte) es el que se publica. Ver [metodología, sección 6.5](docs/metodologia.md#65-validación-del-pvpc-estimado).
- **Publicación estimada.** En el histórico, la hora de publicación de OMIE y REData se estima con una regla documentada. Las filas afectadas llevan `published_estimated = True`.

## Estructura del repositorio

```text
pulso-pvpc/
├── web/                      App React (Vite + TypeScript): barra lateral y vistas
├── site/                     Web publicada: data/*.json (Python) + index.html y app/ (Vite)
├── app/streamlit_app.py      Redirección de la antigua web de Streamlit a Netlify
├── src/pulso/
│   ├── config.py             Rutas, zona horaria, fechas y URLs de las fuentes
│   ├── ingest/               Descarga y normalización (OMIE, REData, Open-Meteo, reglas de publicación)
│   ├── features/             Variables por corte original y calendario
│   ├── models/               Referencias, LightGBM, LASSO-AR, tuning y params.json
│   ├── backtest/             Motor walk-forward, métricas y CLI
│   ├── forecast/             Pronóstico diario, banda adaptativa y escritura de resultados
│   ├── site/                 Datos de la web (site/data/*.json)
│   ├── ahorro.py             Lógica de la calculadora de ahorro (referencia de site/assets/ahorro.js)
│   └── pvpc.py               Estimación del PVPC y su validación
├── tests/                    Pruebas unitarias (incluye prueba anti-fuga)
├── data/
│   ├── raw/                  Datos descargados en resolución nativa
│   ├── processed/            Serie horaria de precios
│   └── outputs/              Resultados del backtest y pronóstico
├── docs/
│   ├── metodologia.md        Detalle técnico del método y de la evaluación
│   ├── fuentes.md            Fuentes de datos y atribuciones
│   └── img/                  Capturas de la web
├── .github/                  CI y tarea diaria (pronóstico y web cada día)
├── netlify.toml              Compilación y publicación de la web en Netlify
├── pyproject.toml            Dependencias, extras y comandos de consola
├── requirements.txt          Solo para la redirección de Streamlit Community Cloud
└── LICENSE                   Licencia MIT
```

## Cómo reproducir

Requisitos: Python 3.11 o superior. Conexión a internet solo para `pulso-ingest` y para las pruebas con `-m network`.

Los comandos son para PowerShell en Windows. En Linux o macOS, la activación del entorno es `source .venv/bin/activate`.

```powershell
# 1. Crear y activar el entorno virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instalar el paquete con las dependencias de desarrollo y de la web
python -m pip install -e ".[dev,site]"

# 3. Actualizar los datos de OMIE, REData y Open-Meteo (incremental, hasta mañana si ya está publicado)
pulso-ingest

# 4. Reproducir el backtest del periodo de evaluación
#    (sobrescribe data/outputs/backtest_*; sin --models lgbm lasso_ar solo se calculan las referencias)
pulso-backtest --models lag7 persistence lgbm lasso_ar --start-date 2025-11-25 --end-date 2026-11-24

# 5. Generar el pronóstico del día (escribe data/outputs/forecast_*)
python -m pulso.forecast

# 6. Generar los datos de la web y arrancarla en local (necesita Node 22)
python -m pulso.site
cd web; npm ci; npm run dev; cd ..

# 7. Ejecutar las pruebas (sin red)
pytest
```

Opciones útiles:

| Comando | Opción | Función |
|---|---|---|
| `pulso-ingest` | `--check` | Solo informa de huecos en la serie horaria, sin descargar. Código de salida 0 si la serie está completa, 1 si no |
| `pulso-ingest` | `--sources omie` / `redata` / `meteo` | Actualiza solo una fuente (por defecto, las tres). Código de salida 1 si falla la meteorología (un fallo meteorológico no interrumpe la descarga de precios) |
| `pulso-ingest` | `--full` | Rehace el histórico desde 2021 |
| `pulso-backtest` | `--horizons`, `--refit-every-days`, `--run-time-local` | Horizontes (por defecto 2 a 7), frecuencia de reentreno (por defecto 28 días) y hora de corte (por defecto 14:00) |
| `python -m pulso.forecast` | `--run-date AAAA-MM-DD`, `--run-time-local HH:MM` | Pronóstico para otra fecha u otra hora de corte |
| `python -m pulso.pvpc` | `--validate` (obligatoria) | Valida la estimación del PVPC frente al PVPC real del año de test. Escribe `data/outputs/pvpc_validation.csv` y `pvpc_validation_summary.json` |
| `pytest` | `-m network` | Ejecuta las pruebas que llaman a las APIs reales |

Para usar otra carpeta de datos, define la variable de entorno `PULSO_DATA_DIR` antes de ejecutar los comandos.

## Despliegue

La web se publica en Netlify (https://pulso-pvpc.netlify.app) con cada push a `main`: Netlify compila `web/` dentro de `site/` (`netlify.toml`). Los datos (`site/data/*.json`) los genera `python -m pulso.site`.

La tarea diaria (`.github/workflows/diario.yml`, ver `.github/DIARIO.md`) descarga los datos, pronostica a las 14:00, regenera la web y sube el resultado a `main`. Una función programada de Netlify la lanza cada día como respaldo del cron de GitHub.

La antigua web de Streamlit Community Cloud se ha retirado: `app/streamlit_app.py` solo redirige a Netlify para no romper enlaces antiguos.

## Hoja de ruta

- **PVPC nivel B.** Aproximar la componente de futuros del PVPC con el histórico reciente del precio spot y comparar su error con el nivel A.
- **Futuros OMIP.** Usar los futuros del mercado como variable para los horizontes largos.

## Fuentes, atribuciones y aviso

Las fuentes de datos, sus atribuciones y las condiciones de uso están en [docs/fuentes.md](docs/fuentes.md).

Este proyecto es un ejercicio de pronóstico con datos públicos. No es una factura, no es asesoramiento energético ni financiero y no recomienda contratar ni modificar ningún servicio. No está afiliado a OMIE, a Red Eléctrica de España ni a Open-Meteo.

## Documentación adicional

- [docs/metodologia.md](docs/metodologia.md): método, validación, resultados detallados y limitaciones.
- [docs/fuentes.md](docs/fuentes.md): fuentes de datos, reglas de publicación y atribuciones.

## Licencia

MIT. Ver [LICENSE](LICENSE).

## Autor

Marco Padilla Gómez · https://www.linkedin.com/in/marco-padilla-gomez/
