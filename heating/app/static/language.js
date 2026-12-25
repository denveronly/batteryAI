"use strict";
// The panel is written in Russian and shown in English unless Russian is chosen. The choice is kept in this browser.
const RUSSIAN = (() => { try { return localStorage.getItem("language") === "ru"; } catch { return false; } })();
const LOCALE = RUSSIAN ? "ru" : "en-GB";
const CYRILLIC = /[а-яё]/i;
let NAMES = {};  // the home's own names and notes, from the settings
const fill = (text, values) => { let next = 0; return text.replace(/\{(\d*)\}/g, (_, n) => values[n ? n - 1 : next++]); };
const lowered = (text) => text.charAt(0).toLowerCase() + text.slice(1);
const capitalized = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const TEMPLATES = Object.entries(EN).filter(([ru]) => ru.includes("{}")).sort(([a], [b]) => b.length - a.length)
  .map(([ru, en]) => [new RegExp(`^${ru.split("{}").map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("(.+?)")}$`, "iu"), en]);
function find(text) {
  for (const book of [NAMES, EN]) for (const [key, up] of [[text, false], [lowered(text), true], [capitalized(text), false]])
    if (Object.hasOwn(book, key)) return up && key !== text ? capitalized(book[key]) : key === text || book === NAMES ? book[key] : lowered(book[key]);
  const noted = /^(.+) \(([^()]+)\)$/.exec(text);  // a reason and the rooms it is about
  if (noted) return `${find(noted[1])} (${tr(noted[2])})`;
  for (const [pattern, en] of TEMPLATES) {
    const match = pattern.exec(text);
    if (match) return fill(en.startsWith("{") ? en : (CYRILLIC.test(text.charAt(0)) && lowered(text) === text ? lowered : String)(en), match.slice(1).map(tr));
  }
  for (const mark of ["; ", ". ", ", ", ": "]) if (text.includes(mark)) return text.split(mark).map(tr).join(mark);
  return text;
}
/** Translates what the add-on says: whole phrases, phrases with values, and lists of them. */
function tr(text) {
  if (RUSSIAN || typeof text !== "string" || !CYRILLIC.test(text)) return text;
  const [, before, core, after] = /^(\s*)([^]*?)(\s*)$/.exec(text);
  return before + find(core) + after;
}
/** The panel's own text: T`Лимит ${x} кВт`. */
function T(parts, ...values) {
  if (RUSSIAN) return String.raw({ raw: parts }, ...values);
  const key = parts.join("{}");
  return Object.hasOwn(EN, key) ? fill(EN[key], values.map(tr)) : tr(String.raw({ raw: parts }, ...values));
}
