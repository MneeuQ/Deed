const { spawn } = require('child_process');
const p = spawn('python', ['deed-mcp.py'], { cwd: process.cwd() });
let buf = '';
const got = {};
p.stdout.on('data', (d) => {
  buf += d.toString('utf8');
  let i;
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i).trim();
    buf = buf.slice(i + 1);
    if (!line) continue;
    const r = JSON.parse(line);
    if (r.id) got[r.id] = r;
  }
});
function send(m) { p.stdin.write(JSON.stringify(m) + '\n'); }
send({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'probe2', version: '0' } } });
send({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'deed_gate', arguments: { rust: ['tankdemo'], base: 'HEAD' } } });
send({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'deed_audit', arguments: { rust: ['tankdemo'], js: ['js/game_pure.js'], samples: 1500 } } });
setTimeout(() => {
  for (const id of [2, 3]) {
    const r = got[id];
    if (!r) { console.log('id', id, 'no response'); continue; }
    const t = r.result.content[0].text;
    console.log('--- id', id, 'isError =', r.result.isError);
    console.log(t.split('\n').filter((l) => l.trim()).slice(0, 4).join('\n'));
    console.log(t.split('\n').filter((l) => l.includes('一句话') || l.includes('GATE:')).join('\n'));
  }
  p.kill(); process.exit(0);
}, 120000);
