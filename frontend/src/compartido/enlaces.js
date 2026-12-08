/* Links de afuera de la página, todos en un solo lugar. */

// Link de invitación al grupo de Telegram donde está Urza. Se saca desde la
// app: entrar al grupo → tocar el nombre → "Enlace de invitación" → copiar.
// Ej: "https://t.me/+AbCdEf123456". Vacío = el botón abre el chat con el bot.
const GRUPO = "";

export const TELEGRAM = GRUPO || "https://t.me/UrzaTiendaBot";
export const TELEGRAM_TEXTO = GRUPO ? "Sumate al grupo de Telegram" : "Hablá con Urza por Telegram";
