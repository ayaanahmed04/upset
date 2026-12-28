// Exercise the shipped fight-detail renderer with each fighter in the first column.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.join(__dirname, '../src/upset/web');
const html = fs.readFileSync(path.join(web, 'research.html'), 'utf8');
const rounds = html.match(/<script id="refresh-round-profile-js">([\s\S]*?)<\/script>/)[1];

let panel;
function h(tag, attrs, ...children) {
  return {tag, attrs, children: children.flat().filter(x => x != null)};
}
function matching(node, tag) {
  if (!node || typeof node !== 'object') return [];
  return [...(node.tag === tag ? [node] : []), ...node.children.flatMap(child => matching(child, tag))];
}
const context = vm.createContext({
  h, renderFighter() {}, renderFight() { panel = undefined; },
  $() { return {querySelector() { return {before(node) { panel = node; }}; }}; }
});
vm.runInContext(fs.readFileSync(path.join(web, 'research_events.js'), 'utf8'), context);
context.renderFight = () => { panel = undefined; };
vm.runInContext(rounds, context);
const cards = vm.runInContext('OFFICIAL_SCORECARDS', context);
function fight(red, blue) {
  const [id, card] = Object.entries(cards).find(([, c]) => c.names[0] === red && c.names[1] === blue);
  return {id, date: card.date, fighters: [{id: card.red}, {id: card.blue}]};
}
const van = fight('Joshua Van', 'Tatsuro Taira');
context.renderFight(van);
assert.equal(matching(panel, 'caption')[0].attrs.text, 'Joshua Van first · Tatsuro Taira second');
assert.deepEqual(matching(panel, 'td').map(e => e.attrs.text).slice(5, 10),
  ['9–10', '10–9', '10–8', '10–9', '39–36']);
context.renderFight({...van, fighters: [...van.fighters].reverse()});
assert.deepEqual(matching(panel, 'td').map(e => e.attrs.text).slice(5, 10),
  ['10–9', '9–10', '8–10', '9–10', '36–39']);
context.renderFight({...van, date: '2025-05-09'});
assert.equal(panel, undefined);
context.renderFight({...van, fighters: [van.fighters[0], {id: 'another-fighter'}]});
assert.equal(panel, undefined);
context.renderFight(fight('Uros Medic', 'Kevin Holland'));
assert.equal(matching(panel, 'td')[1].attrs.text, '9–9');
assert.equal(matching(panel, 'td')[3].attrs.text, '28–28');
assert.ok(matching(panel, 'p')[0].attrs.text.includes('R2 deduction · Uros Medic lost 1 point'));
context.renderFight(fight('Alexandre Pantoja', 'Joshua Van'));
assert.equal(matching(panel, 'table').length, 0);
assert.equal(matching(panel, 'a').length, 1);
console.log('Verified both corner orders, mismatched bouts, point deductions and empty score sheets.');
