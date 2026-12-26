// 5.8: емодзі-картинки замість системних — як на iPhone (Apple) або анімовані Google (у стилі Telegram).
// Картинки програма завантажує раз і зберігає в _system/data/emoji — далі працює й без інтернету.
// Працює для всього інтерфейсу: текст у DOM спостерігається, емодзі замінюються на <img>, сам текстовий вузол
// лишається на місці (порожнім), тож Preact і далі ним керує — при зміні тексту картинки оновлюються.
import { KEY } from "./lib.js";

// 5.9: вибір стилю прибрано — завжди як на iPhone; чого немає в наборі Apple, сервер віддає з Google Noto.
let style = "apple";
export const emojiStyle = () => style;

// які символи BMP показуються як емодзі навіть без FE0F
const EMOJI_DEFAULT = new Set([0x231A, 0x231B, 0x23E9, 0x23EA, 0x23EB, 0x23EC, 0x23F0, 0x23F3, 0x25FD, 0x25FE, 0x2614, 0x2615, 0x267F, 0x2693, 0x26A1, 0x26AA, 0x26AB,
  0x26BD, 0x26BE, 0x26C4, 0x26C5, 0x26CE, 0x26D4, 0x26EA, 0x26F2, 0x26F3, 0x26F5, 0x26FA, 0x26FD, 0x2705, 0x270A, 0x270B, 0x2728, 0x274C, 0x274E, 0x2753, 0x2754,
  0x2755, 0x2757, 0x2795, 0x2796, 0x2797, 0x27B0, 0x27BF, 0x2B1B, 0x2B1C, 0x2B50, 0x2B55, 0x2648, 0x2649, 0x264A, 0x264B, 0x264C, 0x264D, 0x264E, 0x264F, 0x2650,
  0x2651, 0x2652, 0x2653]);
const RX = /(?:\p{Regional_Indicator}{2})|(?:[0-9#*]️?⃣)|(?:\p{Extended_Pictographic}(?:️|︎)?(?:\p{Emoji_Modifier})?(?:‍\p{Extended_Pictographic}(?:️)?(?:\p{Emoji_Modifier})?)*)/gu;
const isEmoji = (m) => {
  if (m.includes("︎")) return false;
  const cp = m.codePointAt(0);
  if (cp >= 0x1F000 || m.length > 2 || m.includes("️") || m.includes("⃣") || m.includes("‍")) return true;
  return EMOJI_DEFAULT.has(cp);
};
const codeOf = (m) => [...m].map((c) => c.codePointAt(0).toString(16)).join("-");
export const emojiUrl = (m, st = style) => `/api/v5/emoji/${st}/${codeOf(m)}?key=${encodeURIComponent(KEY)}`;
const failed = new Set();

const SKIP = "input, textarea, [contenteditable], code, pre, svg, script, style, .no-emj, .cm-editor, .mascot";
function processText(node) {
  const txt = node.__emjSrc !== undefined && node.data === "" ? node.__emjSrc : node.data;
  if (!txt || !/[©-\u{1FAFF}]/u.test(txt)) { cleanupSpan(node); return; }
  const parent = node.parentElement;
  if (!parent || parent.closest(SKIP)) return;
  RX.lastIndex = 0;
  const parts = []; let last = 0, m, any = false;
  while ((m = RX.exec(txt))) {
    if (!isEmoji(m[0]) || failed.has(codeOf(m[0]))) continue;
    if (m.index > last) parts.push(txt.slice(last, m.index));
    parts.push({ e: m[0] }); last = m.index + m[0].length; any = true;
  }
  if (!any) { cleanupSpan(node); return; }
  if (last < txt.length) parts.push(txt.slice(last));
  let span = node.__emjSpan;
  if (!span || !span.isConnected || span.previousSibling !== node) {
    if (span) span.remove();
    span = document.createElement("span"); span.className = "emj-run"; span.__emjFor = node;
    node.__emjSpan = span;
    parent.insertBefore(span, node.nextSibling);
  }
  span.textContent = "";
  for (const p of parts) {
    if (typeof p === "string") { span.appendChild(document.createTextNode(p)); continue; }
    const img = document.createElement("img");
    img.className = "emj"; img.alt = p.e; img.draggable = false; img.decoding = "async"; img.loading = "lazy";
    img.src = emojiUrl(p.e);
    img.onerror = () => { failed.add(codeOf(p.e)); img.replaceWith(document.createTextNode(p.e)); };
    span.appendChild(img);
  }
  node.__emjSrc = txt;
  node.__emjSkip = true;
  node.data = "";
}
function cleanupSpan(node) {
  if (node.__emjSpan) { node.__emjSpan.remove(); node.__emjSpan = null; }
}
function walk(root) {
  if (root.nodeType === 3) { processText(root); return; }
  if (root.nodeType !== 1 || root.closest?.(SKIP) || root.classList?.contains("emj-run")) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.parentElement && !n.parentElement.closest(SKIP) && !n.parentElement.closest(".emj-run") ? 1 : 2) });
  const list = []; let n; while ((n = w.nextNode())) list.push(n);
  list.forEach(processText);
}
let obs = null;
// 7.0: зміни тексту збираємо й обробляємо пачкою, коли браузер вільний (раніше — на кожну зміну,
// і під час живого друку агента це зʼїдало процесор)
const pending = new Set();
let scheduled = 0;
function flush() {
  scheduled = 0;
  const list = [...pending]; pending.clear();
  for (const n of list) {
    if (!n.isConnected) { if (n.nodeType === 3) cleanupSpan(n); continue; }
    if (n.nodeType === 3) { if (n.parentElement && !n.parentElement.closest(".emj-run")) processText(n); }
    else walk(n);
  }
  for (const s of document.querySelectorAll(".emj-run")) if (!s.__emjFor || !s.__emjFor.isConnected) s.remove();
}
const later = () => { if (!scheduled) scheduled = (window.requestIdleCallback || setTimeout)(flush, { timeout: 250 }); };
export function startEmoji() {
  if (obs) return;
  walk(document.body);
  obs = new MutationObserver((muts) => {
    for (const mu of muts) {
      if (mu.type === "characterData") {
        const n = mu.target;
        if (n.__emjSkip && n.data === "") { n.__emjSkip = false; continue; }
        if (n.__emjSpan && n.data !== "") { n.__emjSrc = undefined; }
        if (/[©-\u{1FAFF}]/u.test(n.data) || n.__emjSpan) pending.add(n);
        continue;
      }
      for (const a of mu.addedNodes) { if (!(a.nodeType === 1 && a.classList.contains("emj-run")) && !(a.parentElement && a.parentElement.closest(".emj-run"))) pending.add(a); }
      for (const r of mu.removedNodes) { if (r.nodeType === 3 && r.__emjSpan) pending.add(r); }
    }
    if (pending.size) later();
  });
  obs.observe(document.getElementById("root") || document.body, { subtree: true, childList: true, characterData: true });
}
