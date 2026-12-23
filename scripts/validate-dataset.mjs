// Validates the official Twiggy Genie dataset (v1) and prints a summary.
// Usage: node scripts/validate-dataset.mjs [datasetDir]
// Uses only Node.js built-ins. Reads the files; never modifies them.
// Restaurant descriptions are treated as plain data and are never printed or interpreted.

import { readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const dir = process.argv[2] ?? join(root, 'data', 'raw', 'twiggy_genie_v1');

const errors = [];
const warnings = [];
const check = (ok, msg) => { if (!ok) errors.push(msg); };

function readJson(name) {
  try {
    return JSON.parse(readFileSync(join(dir, name), 'utf8'));
  } catch (err) {
    console.error(`Cannot read ${name} from ${dir}: ${err.message}`);
    console.error('See data/README.md for where to place the dataset.');
    process.exit(1);
  }
}

const restaurants = readJson('restaurants.json');
const dishes = readJson('dishes.json');
const intents = readJson('intents.json');

// ---- Helpers ----
const isStr = (v) => typeof v === 'string' && v.trim() !== '';
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const isInt = (v) => Number.isInteger(v);
const isBool = (v) => typeof v === 'boolean';
const count = (map, key) => map.set(key, (map.get(key) ?? 0) + 1);
const pad = (n, w) => String(n).padStart(w, '0');

// ---- Counts ----
check(Array.isArray(restaurants) && restaurants.length === 120, `Expected 120 restaurants, found ${restaurants.length}`);
check(Array.isArray(dishes) && dishes.length === 3000, `Expected 3000 dishes, found ${dishes.length}`);
check(Array.isArray(intents) && intents.length === 40, `Expected 40 intents, found ${intents.length}`);

// ---- Restaurants ----
const restaurantIds = new Set();
restaurants.forEach((r, i) => {
  const at = `restaurant[${i}] (${r.id})`;
  check(isStr(r.id) && /^R\d{3}$/.test(r.id), `${at}: id must look like R001`);
  check(!restaurantIds.has(r.id), `${at}: duplicate id`);
  restaurantIds.add(r.id);
  for (const f of ['name', 'city', 'cuisine', 'description', 'open_hours']) check(isStr(r[f]), `${at}: ${f} must be a non-empty string`);
  check(isNum(r.lat) && r.lat >= -90 && r.lat <= 90, `${at}: invalid lat`);
  check(isNum(r.lng) && r.lng >= -180 && r.lng <= 180, `${at}: invalid lng`);
  check(isNum(r.rating) && r.rating >= 0 && r.rating <= 5, `${at}: invalid rating`);
  check(isBool(r.is_open), `${at}: is_open must be boolean`);
  check(isInt(r.price_band) && r.price_band >= 1 && r.price_band <= 4, `${at}: price_band must be 1-4`);
});
// IDs preserved: exactly R001..R120
for (let n = 1; n <= 120; n++) check(restaurantIds.has(`R${pad(n, 3)}`), `Missing restaurant id R${pad(n, 3)}`);

// ---- Dishes ----
const dishIds = new Set();
const dishesPerRestaurant = new Map();
const VEG_TYPES = ['veg', 'egg', 'nonveg'];
dishes.forEach((d, i) => {
  const at = `dish[${i}] (${d.id})`;
  check(isStr(d.id) && /^D\d{4}$/.test(d.id), `${at}: id must look like D0001`);
  check(!dishIds.has(d.id), `${at}: duplicate id`);
  dishIds.add(d.id);
  check(restaurantIds.has(d.restaurant_id), `${at}: unknown restaurant_id ${d.restaurant_id}`);
  count(dishesPerRestaurant, d.restaurant_id);
  check(isStr(d.name), `${at}: name must be a non-empty string`);
  check(VEG_TYPES.includes(d.veg_type), `${at}: veg_type must be one of ${VEG_TYPES.join(', ')}`);
  check(isBool(d.jain_friendly), `${at}: jain_friendly must be boolean`);
  check(isInt(d.spice_level) && d.spice_level >= 0 && d.spice_level <= 5, `${at}: spice_level must be an integer 0-5`);
  check(Array.isArray(d.allergens) && d.allergens.every(isStr), `${at}: allergens must be an array of strings`);
  check(isNum(d.price) && d.price > 0, `${at}: price must be a positive number`);
  check(isInt(d.prep_minutes) && d.prep_minutes > 0, `${at}: prep_minutes must be a positive integer`);
  check(isNum(d.rating) && d.rating >= 0 && d.rating <= 5, `${at}: invalid rating`);
});
for (let n = 1; n <= 3000; n++) check(dishIds.has(`D${pad(n, 4)}`), `Missing dish id D${pad(n, 4)}`);
for (const id of restaurantIds) {
  const c = dishesPerRestaurant.get(id) ?? 0;
  check(c === 25, `${id}: expected 25 dishes, found ${c}`);
}

// ---- Intents ----
intents.forEach((t, i) => {
  const at = `intent[${i}] (${t.id})`;
  check(t.id !== undefined, `${at}: missing id`);
  check(isStr(t.text), `${at}: text must be a non-empty string`);
  check(t.profile && typeof t.profile === 'object', `${at}: profile must be an object`);
  check(t.expect && typeof t.expect === 'object', `${at}: expect must be an object`);
});

// ---- Statistics (all computed from the files) ----
const cities = new Map();
restaurants.forEach((r) => count(cities, r.city));
const openCount = restaurants.filter((r) => r.is_open === true).length;

const vegTypes = new Map();
const allergens = new Map();
const spice = new Map();
dishes.forEach((d) => {
  count(vegTypes, d.veg_type);
  count(spice, d.spice_level);
  (Array.isArray(d.allergens) ? d.allergens : []).forEach((a) => count(allergens, a));
});
const jainCount = dishes.filter((d) => d.jain_friendly === true).length;
const prices = dishes.map((d) => d.price).filter(isNum);
const preps = dishes.map((d) => d.prep_minutes).filter(isNum);
const distinctTexts = new Set(intents.map((t) => String(t.text).trim().toLowerCase())).size;

// README documents spice_level as 1-5; level 0 is accepted but flagged.
const spiceZero = spice.get(0) ?? 0;
if (spiceZero > 0) warnings.push(`${spiceZero} dishes have spice_level 0, but the dataset README documents 1-5.`);

// ---- Output ----
const sorted = (map) => [...map].sort((a, b) => b[1] - a[1]);
const list = (map) => sorted(map).map(([k, v]) => `    ${String(k).padEnd(14)} ${v}`).join('\n');

console.log(`Twiggy Genie dataset validation\nSource: ${dir}\n`);
console.log(`Restaurants:     ${restaurants.length}`);
console.log(`Dishes:          ${dishes.length}`);
console.log(`Intents:         ${intents.length} (${distinctTexts} distinct texts)\n`);
console.log(`Cities:\n${list(cities)}\n`);
console.log(`Open / closed:   ${openCount} open, ${restaurants.length - openCount} closed\n`);
console.log(`Dietary (veg_type):\n${list(vegTypes)}`);
console.log(`Jain-friendly:   ${jainCount}\n`);
console.log(`Allergen frequencies:\n${list(allergens)}`);
console.log(`    (no allergens)  ${dishes.filter((d) => Array.isArray(d.allergens) && d.allergens.length === 0).length}\n`);
console.log(`Price range:     ₹${Math.min(...prices)} – ₹${Math.max(...prices)}`);
console.log(`Prep time range: ${Math.min(...preps)} – ${Math.max(...preps)} minutes\n`);
console.log(`Spice levels:\n${[...spice].sort((a, b) => a[0] - b[0]).map(([k, v]) => `    ${String(k).padEnd(14)} ${v}`).join('\n')}\n`);

warnings.forEach((w) => console.log(`WARNING: ${w}`));
if (errors.length) {
  console.log(`\nFAILED: ${errors.length} error(s)`);
  errors.slice(0, 50).forEach((e) => console.log(`  - ${e}`));
  if (errors.length > 50) console.log(`  ...and ${errors.length - 50} more`);
  process.exit(1);
}
console.log('\nPASSED: all validation checks succeeded.');
