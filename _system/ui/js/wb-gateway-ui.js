import { getLang } from "./i18n.js";

export const gL = (uk, en) => getLang() === "en" ? en : uk;
export function gatewayHint(gw = {}) {
  const labels = {
    "missing": ["Додайте свій ключ у MistralEmber.", "Add your API key in MistralEmber."],
    "unchecked": ["Ключ налаштовано. Перевірте, які API-моделі він відкриває.", "Key configured. Check which API models it can access."],
    "denied": ["Постачальник відмовив у доступі. Перевірте ключ у MistralEmber.", "Access denied by the provider. Check the key in MistralEmber."],
    "rate-limited": ["Постачальник обмежив частоту запитів. Спробуйте пізніше.", "The provider rate-limited this check. Try again later."],
    "unavailable": ["Каталог не відповів. Це не означає, що ключ недійсний.", "The catalogue did not respond. This does not mean the key is invalid."],
    "no-matches": ["Ключ дійсний. Підтримуваних моделей у його каталозі немає.", "The key is valid, but no supported models appeared in its catalogue."],
    "verified": ["Доступні для вашого ключа: " + (gw.models || []).length + ". Запити йдуть через CodeBuddy CLI.", "Available for your key: " + (gw.models || []).length + ". Requests go through CodeBuddy CLI."],
    "profile-error": ["Не вдалося відкрити налаштування MistralEmber.", "Could not open MistralEmber settings."]
  };
  return gL(...(labels[gw.status] || labels[gw.configured ? "unchecked" : "missing"]));
}
export function gatewayRowHint(m, gw, cli) {
  if (!cli.found) return gL("Потрібен CodeBuddy CLI", "CodeBuddy CLI is required");
  if (m.disabled_by_user) return gL("Вимкнено в MistralEmber", "Disabled in MistralEmber");
  if (m.usable) return gL("Власний API-ключ", "Your API key");
  if (gw.verified) return gL("Немає в каталозі цього ключа", "Not listed for this key");
  return gw.configured ? gL("Каталог не підтверджено", "Catalogue not verified") : gL("Ключ не налаштовано", "No key configured");
}
