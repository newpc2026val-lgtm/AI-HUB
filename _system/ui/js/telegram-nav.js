import {html} from "./lib.js";
import {useLang} from "./i18n.js";
import {NativePaneStatus} from "./native-pane-status.js";

export const tgPanes = [
  ["overview", "activity", "Огляд", "Overview"],
  ["moderation", "list", "Модерація", "Moderation"],
  ["settings", "settings", "Налаштування", "Settings"]
];

const legacy = Object.freeze({rules:"moderation", journal:"moderation", lab:"settings"});
export function telegramLabel(en) { return en ? "Telegram Chatbot" : "Чат-бот Telegram"; }

export function telegramPaneMeta(request) {
  const known = tgPanes.find(item => item[0] === request);
  const alias = Object.hasOwn(legacy,request) ? legacy[request] : "";
  const row = known || tgPanes.find(item => item[0] === alias) || tgPanes[0];
  return {raw: known || alias ? request : row[0], section:row[0], row};
}

export function TgMark() {
  return html`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M3 10.9 20.3 4l-3.1 15.6-5.1-4.4-3.3 2.6.4-4.9 7.1-6-9.1 5.1z" fill="currentColor"/>
  </svg>`;
}

export function TelegramPage({pane}) {
  const en = useLang() === "en";
  const {raw, row} = telegramPaneMeta(pane);
  const title = row[en ? 3 : 2];
  return html`<section key=${raw} class="me-slot" data-telegram-pane=${raw} aria-label=${telegramLabel(en) + " · " + title}>
    <${NativePaneStatus} pane=${raw} title=${telegramLabel(en) + " · " + title} en=${en}/>
  </section>`;
}