import fs from 'node:fs';
import { evaluate } from './model.mjs';
const file=process.argv[2];
if(!file)throw new Error('Usage: node value.mjs INPUT.json');
const result=evaluate(JSON.parse(fs.readFileSync(file,'utf8')));
console.log(JSON.stringify(result,null,2));
if(result.status==="HOLD")process.exitCode=2;
