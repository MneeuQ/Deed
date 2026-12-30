// 用一个最小 MCP 客户端走一遍 initialize -> tools/list -> tools/call
const { spawn } = require('child_process');
const p = spawn('python', ['deed-mcp.py'], { cwd: process.cwd() });

let buf = '';
const pending = [];
p.stdout.on('data', (d) => {
  buf += d.toString('utf8');
  let i;
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i).trim();
    buf = buf.slice(i + 1);
    if (line) pending.push(JSON.parse(line));
  }
});
p.stderr.on('data', (d) => console.error('[server stderr]', d.toString().slice(0, 300)));

function send(msg) { p.stdin.write(JSON.stringify(msg) + '\n'); }

send({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'probe', version: '0' } } });
send({ jsonrpc: '2.0', method: 'notifications/initialized' });
send({ jsonrpc: '2.0', id: 2, method: 'tools/list' });
send({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'deed_trust', arguments: { rust: ['tankdemo'], js: ['js/game_pure.js'] } } });

setTimeout(() => {
  for (const r of pending) {
    if (r.id === 1) console.log('INIT ok:', r.result.serverInfo.name, r.result.protocolVersion);
    if (r.id === 2) console.log('TOOLS:', r.result.tools.map((t) => t.name).join(', '));
    if (r.id === 3) {
      console.log('CALL isError =', r.result.isError);
      console.log(r.result.content[0].text.split('\n').slice(0, 6).join('\n'));
    }
  }
  p.kill();
  process.exit(0);
}, 25000);
