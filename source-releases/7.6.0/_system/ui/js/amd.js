// Маленький рендер Markdown → Preact (без HTML-рядків, тож безпечно). Емодзі — картинки як на iPhone.
// live=true: останній абзац друкується «по словах» — кожне нове слово мʼяко зʼявляється (без курсора, що блимає).
import { html, h } from "./lib.js";
// 6.4: перенесено з 7.0 — легкий Markdown на Preact, живий друк по словах

const EMOJI = /(\p{Regional_Indicator}{2}|[0-9#*]️?⃣|\p{Extended_Pictographic}(?:️|︎)?(?:\p{Emoji_Modifier})?(?:‍\p{Extended_Pictographic}(?:️)?(?:\p{Emoji_Modifier})?)*)/u;
const EMOJI_G = new RegExp(EMOJI.source, "gu");
const code = (m) => [...m].map((c) => c.codePointAt(0).toString(16)).filter((x) => x !== "fe0e").join("-");
function emojis(text) { return text; }   // емодзі-картинки ставить emoji.js

// ── рядкові елементи ─────────────────────────────────────────────────────────
const INLINE = /(`+)([\s\S]*?[^`])\1(?!`)|\*\*([\s\S]+?)\*\*|__([\s\S]+?)__|(?<![\w*])\*(?!\s)([^*]+?)\*(?!\w)|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"»])/g;
function inline(text, key = "") {
  const out = []; let last = 0, m, i = 0;
  const re = new RegExp(INLINE.source, "g");          // своя копія: функція рекурсивна (жирний усередині посилання тощо)
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(emojis(text.slice(last, m.index), key + "t" + i));
    const k = key + "i" + i++;
    if (m[2] !== undefined) out.push(html`<code key=${k}>${m[2]}</code>`);
    else if (m[3] !== undefined || m[4] !== undefined) out.push(html`<strong key=${k}>${inline(m[3] ?? m[4], k)}</strong>`);
    else if (m[5] !== undefined) out.push(html`<em key=${k}>${inline(m[5], k)}</em>`);
    else if (m[6] !== undefined) out.push(html`<a key=${k} href=${m[7]} target="_blank" rel="noreferrer">${m[6]}</a>`);
    else if (m[8] !== undefined) out.push(html`<a key=${k} href=${m[8]} target="_blank" rel="noreferrer">${m[8]}</a>`);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(emojis(text.slice(last), key + "z"));
  return out;
}
// слова останнього абзацу при живому друці — кожне зі своєю анімацією появи
// 6.4: спершу звичайне форматування (жирний, код, посилання), а прості слова — кожне з анімацією
function words(text, key) {
  const out = [];
  inline(text, key).forEach((seg, si) => {
    if (typeof seg !== "string") { out.push(html`<span key=${key + "x" + si} class="w">${seg}</span>`); return; }
    seg.split(/(\s+)/).forEach((w, i) => out.push(/^\s*$/.test(w) ? w : html`<span key=${key + "s" + si + "_" + i} class="w">${w}</span>`));
  });
  return out;
}

// ── блоки ───────────────────────────────────────────────────────────────────
export function parse(src) {
  const lines = String(src || "").replace(/\r/g, "").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const ln = lines[i];
    const fence = ln.match(/^\s*(```+|~~~+)\s*([\w+#.-]*)/);
    if (fence) {
      const body = []; i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
      i++;
      blocks.push({ t: "code", lang: fence[2], text: body.join("\n") });
      continue;
    }
    if (!ln.trim()) { i++; continue; }
    const hd = ln.match(/^(#{1,6})\s+(.*)$/);
    if (hd) { blocks.push({ t: "h", n: Math.min(4, hd[1].length), text: hd[2] }); i++; continue; }
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(ln)) { blocks.push({ t: "hr" }); i++; continue; }
    if (/^\s*\|.*\|\s*$/.test(ln) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { if (!/^\s*\|?\s*:?-{2,}/.test(lines[i])) rows.push(lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim())); i++; }
      blocks.push({ t: "table", rows });
      continue;
    }
    if (/^\s*>/.test(ln)) {
      const body = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) body.push(lines[i++].replace(/^\s*>\s?/, ""));
      blocks.push({ t: "quote", text: body.join("\n") });
      continue;
    }
    const li = ln.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
    if (li) {
      const ordered = /\d/.test(li[2]);
      const items = [];
      while (i < lines.length) {
        const m = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
        if (m) { items.push({ text: m[3].replace(/^\[( |x)\]\s*/i, ""), done: /^\[x\]/i.test(m[3]), task: /^\[( |x)\]/i.test(m[3]), indent: m[1].length }); i++; }
        else if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && items.length) { items[items.length - 1].text += " " + lines[i].trim(); i++; }
        else break;
      }
      blocks.push({ t: ordered ? "ol" : "ul", items });
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(\s*(```|~~~)|#{1,6}\s|\s*>|\s*([-*+]|\d+[.)])\s+)/.test(lines[i])) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    blocks.push({ t: "p", text: para.join("\n") });
  }
  return blocks;
}

export function Markdown({ text, live = false, cls = "" }) {
  const blocks = parse(text);
  const lastIdx = blocks.length - 1;
  return html`<div class=${"md " + cls}>${blocks.map((b, bi) => {
    const k = "b" + bi;
    const animate = live && bi === lastIdx && (b.t === "p" || b.t === "h");
    const body = (t) => (animate ? words(t, k) : inline(t, k));
    const appear = live && bi === lastIdx ? "appear" : "";
    switch (b.t) {
      case "code": return html`<pre key=${k} class=${appear}><code>${b.text}</code></pre>`;
      case "h": return h("h" + (b.n + 1), { key: k, class: appear }, body(b.text));
      case "hr": return html`<hr key=${k} />`;
      case "quote": return html`<blockquote key=${k}>${inline(b.text, k)}</blockquote>`;
      case "table": return html`<div key=${k} class="tbl"><table><thead><tr>${(b.rows[0] || []).map((c, ci) => html`<th key=${ci}>${inline(c, k + ci)}</th>`)}</tr></thead>
        <tbody>${b.rows.slice(1).map((r, ri) => html`<tr key=${ri}>${r.map((c, ci) => html`<td key=${ci}>${inline(c, k + ri + "c" + ci)}</td>`)}</tr>`)}</tbody></table></div>`;
      case "ul": case "ol": return h(b.t, { key: k, class: appear }, b.items.map((it, ii) => html`<li key=${ii} class=${it.task ? "task" : ""} style=${it.indent ? `margin-left:${Math.min(4, Math.floor(it.indent / 2)) * 14}px` : ""}>
        ${it.task ? html`<span class=${"chk" + (it.done ? " on" : "")}></span>` : null}${live && bi === lastIdx && ii === b.items.length - 1 ? words(it.text, k + ii) : inline(it.text, k + ii)}</li>`));
      default: return html`<p key=${k} class=${appear}>${body(b.text)}</p>`;
    }
  })}</div>`;
}

export const plain = (s) => String(s || "").replace(/```[\s\S]*?```/g, " ").replace(/[*_`#>|]+/g, "").replace(/\s+/g, " ").trim();
