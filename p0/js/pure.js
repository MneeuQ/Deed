// @requires true
// @ensures result.length === 7
// @ensures result[0] === '#'
// @ensures result === result.toLowerCase()
function toHex(rgb, g, b) {
  const arr = Array.isArray(rgb) ? rgb : [rgb, g, b];
  return '#' + arr.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
}

// @param cb unit
// @param cs unit
// @requires cb >= 0 && cb <= 1
// @requires cs >= 0 && cs <= 1
// @ensures result >= 0 && result <= 1
function softLight(cb, cs) {
  if (cs <= 0.5) return cb - (1 - 2 * cs) * cb * (1 - cb);
  const d = cb <= 0.25 ? ((16 * cb - 12) * cb + 4) * cb : Math.sqrt(cb);
  return cb + (2 * cs - 1) * (d - cb);
}

function toRGB(hex) {
  const h = hex.replace('#', '');
  const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
