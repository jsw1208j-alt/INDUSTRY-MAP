import fs from 'node:fs';
import assert from 'node:assert/strict';
import {replay} from './replay.js';
const here = new URL('.', import.meta.url);
const read = name => fs.readFileSync(new URL(name, here), 'utf8');
const serialized = read('scores.json');
const data = JSON.parse(serialized);
assert.equal(data.securities.length, 72);
assert.equal(data.months.length, 21);
for (const [count, fee, expected] of [[5,25,.779061],[10,25,.247149],[15,25,.350295],[72,25,.259172],[10,50,.192288],[72,50,.247988]]) {
  assert.ok(Math.abs(replay(data,count,fee).net - expected) < 0.000001, `Replay discrepancy: ${count}/${fee}`);
}
const html = read('index.template.html')
  .replace('@@DATA@@', () => serialized.replaceAll('<', '\\u003c'))
  .replace('@@ENGINE@@', () => read('replay.js'));
const output = new URL('dist/',here);
fs.mkdirSync(output,{recursive:true});
fs.writeFileSync(new URL('index.html',output),html);
console.log('Verified all six scenarios and built the standalone HTML.');
