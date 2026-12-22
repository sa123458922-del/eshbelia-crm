// Fails if ar.json and en.json don't have exactly the same keys (run in CI).
import { readFileSync } from "node:fs";

const load = (locale) => JSON.parse(readFileSync(new URL(`../messages/${locale}.json`, import.meta.url)));

function keys(obj, prefix = "") {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === "object" ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

const ar = new Set(keys(load("ar")));
const en = new Set(keys(load("en")));
const missingInAr = [...en].filter((k) => !ar.has(k));
const missingInEn = [...ar].filter((k) => !en.has(k));

if (missingInAr.length || missingInEn.length) {
  if (missingInAr.length) console.error("Missing in ar.json:\n  " + missingInAr.join("\n  "));
  if (missingInEn.length) console.error("Missing in en.json:\n  " + missingInEn.join("\n  "));
  process.exit(1);
}
console.log(`i18n OK: ${ar.size} keys in both locales`);
