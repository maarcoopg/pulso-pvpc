# Pronóstico diario: cómo se lanza

El flujo `Pronóstico diario` (`.github/workflows/diario.yml`) se adapta a la hora a la que
arranca de verdad, porque GitHub retrasa a veces los cron muchas horas:

| Arranca (hora peninsular) | Qué hace |
|---|---|
| antes de las 11:30 | **temprano**: descarga OMIE, REData y Open-Meteo (con plazo antes del corte) y sube solo datos |
| 11:30 – 13:50 | **a tiempo**: espera a que OMIE publique mañana, descarga el resto, espera al corte de las 14:00 y pronostica |
| después de las 13:50 | **tarde**: pronostica con lo ya guardado (todo anterior al corte) y luego descarga datos nuevos para mañana |

Si el pronóstico del día ya está guardado, las ejecuciones siguientes de ese día no hacen
nada (salvo `workflow_dispatch` con `forzar`).

## Disparador externo (recomendado)

Los cron de GitHub no garantizan la hora. Para asegurar una ejecución a tiempo, un servicio
de cron externo (por ejemplo cron-job.org) puede lanzar el flujo cada día a las **12:20
hora peninsular** con una petición:

```
POST https://api.github.com/repos/maarcoopg/pulso-pvpc/actions/workflows/diario.yml/dispatches
Accept: application/vnd.github+json
Authorization: Bearer <token>
X-GitHub-Api-Version: 2022-11-28

{"ref": "main"}
```

El token debe ser un *fine-grained personal access token* limitado al repositorio
`pulso-pvpc` con el permiso **Actions: Read and write** y nada más. Guárdalo solo en el
servicio de cron, nunca en el repositorio.
