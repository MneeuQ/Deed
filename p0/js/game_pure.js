// @param pts pts
// @requires pts.length >= 1
// @ensures result.x0 <= result.x1
// @ensures result.y0 <= result.y1
// @ensures result.w === result.x1 - result.x0
// @ensures result.h === result.y1 - result.y0
function bbox(pts) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
}

// @param pts pts
// @param y number
// @requires pts.length >= 3
// @ensures result === null || result[0] <= result[1]
// @ensures (result !== null) === pts.some((p, i) => { const q = pts[(i + 1) % pts.length]; return p[1] !== q[1] && (p[1] - y) * (q[1] - y) <= 0; })
// @ensures result === null || pts.some((p, i) => { const q = pts[(i + 1) % pts.length]; return p[1] !== q[1] && (p[1] - y) * (q[1] - y) <= 0 && Math.abs(p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]) - result[0]) < 1e-6; })
// @ensures result === null || pts.every((p, i) => { const q = pts[(i + 1) % pts.length]; if (p[1] === q[1] || (p[1] - y) * (q[1] - y) > 0) return true; const x = p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]); return x >= result[0] - 1e-6 && x <= result[1] + 1e-6; })
function spanAt(pts, y) {
  let a = Infinity, b = -Infinity;
  for (let i = 0; i < pts.length; i++) {
    const [x0, y0] = pts[i], [x1, y1] = pts[(i + 1) % pts.length];
    if (y0 !== y1 && (y0 - y) * (y1 - y) <= 0) { const x = x0 + (x1 - x0) * (y - y0) / (y1 - y0); a = Math.min(a, x); b = Math.max(b, x); }
  }
  return a <= b ? [a, b] : null;
}

// @param a hex
// @param b hex
// @param t unit
// @ensures result.length === 7
// @ensures result[0] === '#'
// @ensures t !== 0 || result === a
// @ensures t !== 1 || result === b
function mix(a, b, t) {
  const A = toRGB(a), B = toRGB(b);
  return toHex(A.map((v, i) => v + (B[i] - v) * t));
}

// @param c hex
// @param k number
// @ensures result.length === 7
// @ensures result[0] === '#'
// @ensures k < 1 || result === '#fff7e8'
// @ensures k > -1 || result === '#2b1a0e'
function shade(c, k) {
  return k < 0 ? mix(c, '#2b1a0e', Math.min(1, -k)) : mix(c, '#fff7e8', Math.min(1, k));
}

function toHex(rgb, g, b) {
  const arr = Array.isArray(rgb) ? rgb : [rgb, g, b];
  return '#' + arr.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
}

function toRGB(hex) {
  const h = hex.replace('#', '');
  const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function softLight(cb, cs) {
  if (cs <= 0.5) return cb - (1 - 2 * cs) * cb * (1 - cb);
  const d = cb <= 0.25 ? ((16 * cb - 12) * cb + 4) * cb : Math.sqrt(cb);
  return cb + (2 * cs - 1) * (d - cb);
}
