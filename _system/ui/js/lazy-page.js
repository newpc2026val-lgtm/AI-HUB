// Defer secondary routes until needed. The dashboard and sidebar stay interactive
// if a page fails to load; retries never discard drafts by reloading the app.
import { html, useState, useLayoutEffect, Loader, Empty } from "./lib.js";
import { t } from "./i18n.js";

function lazyPage(path, name) {
  let Page = null, pending = null, failed = false;
  function load() {
    if (!pending) {
      const url = failed ? path + "?retry=" + Date.now() : path;
      pending = import(url).then((module) => {
        if (typeof module[name] !== "function") throw new Error("Missing page: " + name);
        Page = module[name];
      }).catch((error) => {
        failed = true;
        pending = null;
        throw error;
      });
    }
    return pending;
  }
  return function DeferredPage(props) {
    const [state, setState] = useState(Page ? "ready" : "loading");
    useLayoutEffect(() => {
      if (Page || state !== "loading") return;
      let active = true;
      load().then(
        () => { if (active) setState("ready"); },
        () => { if (active) setState("failed"); },
      );
      return () => { active = false; };
    }, [state]);
    if (Page) return html`<${Page} ...${props} />`;
    if (state === "failed") return html`<div class="page" role="alert">
      <${Empty} icon="wifi-off" title=${t("Не вдалося завантажити сторінку")}>
        <button class="btn" onClick=${() => setState("loading")}>${t("Спробувати знову")}</button>
      </${Empty}>
    </div>`;
    return html`<div class="page" role="status" aria-live="polite">
      <${Loader} label=${t("Завантажую сторінку…")} />
    </div>`;
  };
}

export const PracticeChatPage = lazyPage("./pages/chat.js", "PracticeChatPage");
export const ChatPage = lazyPage("./pages/chat.js", "ChatPage");
export const RoomsPage = lazyPage("./pages/rooms.js", "RoomsPage");
export const SettingsPage = lazyPage("./pages/settings.js", "SettingsPage");
export const ModelsPage = lazyPage("./pages/models.js", "ModelsPage");
export const WbPage = lazyPage("./pages/wb.js", "WbPage");
export const WbChatPage = lazyPage("./pages/wb.js", "WbChatPage");
