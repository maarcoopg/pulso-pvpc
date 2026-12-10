# Pronóstico diario: cómo se lanza

El flujo `Pronóstico diario` (`.github/workflows/diario.yml`) se adapta a la hora a la que
arranca de verdad, porque GitHub retrasa a veces los cron muchas horas:

| Arranca (hora peninsular) | Qué hace |
|---|---|
| antes de las 11:30 | **temprano**: descarga OMIE, REData y Open-Meteo (con plazo antes del corte), regenera la web con el precio real de hoy (sin tocar el pronóstico) y lo sube |
| 11:30 – 13:50 | **a tiempo**: espera a que OMIE publique mañana, descarga el resto, espera al corte de las 14:00 y pronostica |
| después de las 13:50 | **tarde**: pronostica con lo ya guardado (todo anterior al corte) y luego descarga datos nuevos para mañana |

Si el pronóstico del día ya está guardado, las ejecuciones siguientes de ese día no hacen
nada (salvo `workflow_dispatch` con `forzar`).

## Disparador externo: función programada de Netlify

Los cron de GitHub no garantizan la hora. Netlify ejecuta cada día
`netlify/functions/disparar-diario.mjs` a las **11:20 UTC** (12:20 en invierno, 13:20 en
verano, hora peninsular), que lanza el flujo con `workflow_dispatch`. Los cron de GitHub
siguen como respaldo: si el pronóstico ya está hecho, no hacen nada.

Puesta en marcha (una vez, la hace el dueño del repositorio):

1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens**
   → *Generate new token*. Repositorio: solo `maarcoopg/pulso-pvpc`. Permisos de
   repositorio: **Actions: Read and write** (Metadata: Read se añade solo). Nada más.
   Caducidad: la máxima que permita (y apuntar la fecha para renovarlo).
2. Netlify → proyecto `pulso-pvpc` → Project configuration → Environment variables →
   *Add a variable*: clave `GITHUB_DISPATCH_TOKEN`, valor el token, ámbito **Functions**,
   marcada como secreta.
3. Volver a publicar el último deploy de producción (Deploys → *Trigger deploy*) para que la
   función lea la variable.

Comprobación: Netlify → Logs → Functions → `disparar-diario` debe mostrar «Pronóstico diario
lanzado.» y en GitHub → Actions aparece una ejecución `workflow_dispatch` hacia las 11:20 UTC.
El token nunca va al repositorio.
