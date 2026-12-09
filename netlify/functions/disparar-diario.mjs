// Función programada de Netlify: lanza cada día el flujo «Pronóstico diario» de GitHub Actions.
// Los cron de GitHub llegan a retrasarse horas; Netlify ejecuta esta función a su hora.
// 11:20 UTC = 12:20 en invierno y 13:20 en verano (hora peninsular): en ambos casos el flujo
// arranca en modo «a tiempo» (11:30–13:50), espera a OMIE y al corte de las 14:00 y pronostica.
// Si el pronóstico del día ya está hecho, el flujo no hace nada.
//
// Necesita la variable de entorno GITHUB_DISPATCH_TOKEN en Netlify (fine-grained token solo
// para maarcoopg/pulso-pvpc con «Actions: Read and write»). Ver .github/DIARIO.md.

const URL_DISPATCH =
  'https://api.github.com/repos/maarcoopg/pulso-pvpc/actions/workflows/diario.yml/dispatches';

export default async () => {
  const token = process.env.GITHUB_DISPATCH_TOKEN;
  if (!token) {
    console.error('Falta GITHUB_DISPATCH_TOKEN: no se lanza el pronóstico diario.');
    return new Response('sin token', {status: 500});
  }
  const r = await fetch(URL_DISPATCH, {
    method: 'POST',
    headers: {
      Accept: 'application/vnd.github+json',
      Authorization: `Bearer ${token}`,
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'pulso-pvpc-netlify',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ref: 'main'}),
  });
  if (r.status !== 204) {
    console.error(`GitHub respondió ${r.status}: ${(await r.text()).slice(0, 300)}`);
    return new Response(`error ${r.status}`, {status: 502});
  }
  console.log('Pronóstico diario lanzado.');
  return new Response('ok');
};

export const config = {schedule: '20 11 * * *'};
