import {en} from './en';
import {es, type Dic} from './es';
import {leerRuta} from './rutas';

// Cambiar de idioma carga otra página, así que el idioma es fijo durante toda la visita.
export const IDIOMA = leerRuta(location.pathname).idioma;
export const LOCALE = IDIOMA === 'en' ? 'en-GB' : 'es-ES';
export const T: Dic = IDIOMA === 'en' ? en : es;
