import { TELEGRAM, TELEGRAM_TEXTO } from "../compartido/enlaces.js";

/* Lleva al grupo de Telegram. En el inicio va con texto; al pie del chat, sólo el logo. */
export default function BotonTelegram({ conTexto = false }) {
  return (
    <a
      className={`telegram${conTexto ? " con-texto" : ""}`}
      href={TELEGRAM}
      target="_blank"
      rel="noreferrer"
      title={conTexto ? undefined : TELEGRAM_TEXTO}
      aria-label={TELEGRAM_TEXTO}
    >
      <span className="telegram-logo" aria-hidden="true" />
      {conTexto && TELEGRAM_TEXTO}
    </a>
  );
}
