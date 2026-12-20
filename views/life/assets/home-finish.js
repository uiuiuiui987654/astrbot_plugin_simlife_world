/* The colour and pattern she gave a piece of furniture, a wall, a floor or a rug.
 *
 * The house is built from fixed models (a lilac duvet, an oak desk …). When home_change
 * records 「床单换成浅蓝色条纹」 the item arrives with finish {color, pattern}; this file puts
 * that colour on the model: the 3D room recolours the piece's main surface (and the parts
 * that had the same hue), the 2D view washes the piece with it, icons get a swatch.
 * Room surfaces (wall / floor / rug) come as {room: {part: look}} from /api/home_items.
 */
(function (root) {
  'use strict';

  function rgb(hex) {
    var h = String(hex || '').replace('#', '');
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    var n = parseInt(h, 16);
    if (h.length !== 6 || isNaN(n)) return null;
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function hex(c) {
    return '#' + c.map(function (v) { return ('0' + Math.max(0, Math.min(255, Math.round(v))).toString(16)).slice(-2); }).join('');
  }
  function mix(a, b, t) {
    var x = rgb(a), y = rgb(b);
    if (!x || !y) return a;
    return hex([x[0] + (y[0] - x[0]) * t, x[1] + (y[1] - x[1]) * t, x[2] + (y[2] - x[2]) * t]);
  }
  function hsl(c) {
    var r = c[0] / 255, g = c[1] / 255, b = c[2] / 255, max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min, h = 0, s = 0;
    if (d > 1e-4) {
      s = d / (1 - Math.abs(2 * l - 1));
      h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
      h = (h * 60 + 360) % 360;
    }
    return { h: h, s: s, l: l, d: d };
  }
  function valid(color) { return !!rgb(color); }
  function shown(finish) { return !!(finish && (valid(finish.color) || finish.pattern)); }

  // one tile of the pattern, painted on a canvas (the 3D kit turns it into a repeating texture)
  function paint(pattern, color) {
    var light = mix(color, '#ffffff', .62), deep = mix(color, '#2b2630', .22);
    return function (c, w, h) {
      c.fillStyle = color; c.fillRect(0, 0, w, h);
      var i, j, s;
      if (pattern === 'stripes') {
        c.fillStyle = light; s = w / 4;
        for (i = 0; i < 4; i++) c.fillRect(i * s + s * .28, 0, s * .34, h);
        c.fillStyle = deep + '55';
        for (i = 0; i < 4; i++) c.fillRect(i * s + s * .12, 0, s * .05, h);
      } else if (pattern === 'plaid') {
        s = w / 2;
        c.fillStyle = light + 'b0';
        for (i = 0; i < 2; i++) { c.fillRect(i * s + s * .3, 0, s * .4, h); c.fillRect(0, i * s + s * .3, w, s * .4); }
        c.fillStyle = deep + '66';
        for (i = 0; i < 2; i++) { c.fillRect(i * s + s * .08, 0, s * .06, h); c.fillRect(0, i * s + s * .08, w, s * .06); }
      } else if (pattern === 'dots') {
        c.fillStyle = light; s = w / 4;
        for (i = 0; i < 4; i++) for (j = 0; j < 4; j++) {
          c.beginPath(); c.arc(i * s + s / 2 + (j % 2 ? s / 2 : 0), j * s + s / 2, s * .17, 0, Math.PI * 2); c.fill();
        }
      } else if (pattern === 'floral') {
        s = w / 3;
        for (i = 0; i < 3; i++) for (j = 0; j < 3; j++) {
          var x = i * s + s / 2 + (j % 2 ? s / 2 : 0), y = j * s + s / 2;
          c.fillStyle = light;
          for (var p = 0; p < 5; p++) {
            var a = p * Math.PI * 2 / 5;
            c.beginPath(); c.arc(x + Math.cos(a) * s * .13, y + Math.sin(a) * s * .13, s * .1, 0, Math.PI * 2); c.fill();
          }
          c.fillStyle = deep; c.beginPath(); c.arc(x, y, s * .06, 0, Math.PI * 2); c.fill();
        }
      }
    };
  }

  // ---- 3D: recolour the main surface of one piece
  function tint(kit, group, finish) {
    if (!kit || !group || !shown(finish)) return 0;
    var T = kit.T, tex = kit.tex || {}, stats = [], seen = new Map(), size = new T.Vector3();
    group.traverse(function (o) {
      var m = o.material;
      if (!o.isMesh || !m || Array.isArray(m) || o.userData.character) return;
      if (!m.isMeshStandardMaterial || m.transparent || m.opacity < 1 || (m.metalness || 0) > .35) return;
      if (m.emissive && (m.emissiveIntensity || 0) > 0 && m.emissive.r + m.emissive.g + m.emissive.b > .05) return;
      var g = o.geometry; if (!g) return;
      if (!g.boundingBox) g.computeBoundingBox();
      g.boundingBox.getSize(size); size.multiply(o.scale);
      var area = 2 * (Math.abs(size.x * size.y) + Math.abs(size.y * size.z) + Math.abs(size.x * size.z));
      var e = seen.get(m);
      if (!e) {
        var weave = m.map === tex.cloth || m.map === tex.quilt, wood = !!tex.wood && m.map === tex.wood;
        var c = hsl(rgb('#' + m.color.getHexString()) || [255, 255, 255]);  // as displayed (sRGB), not the linear working values
        e = { mat: m, area: 0, meshes: [], weave: weave, wood: wood, baked: !!m.map && !weave, hsl: c, soft: weave || (!m.map && m.roughness >= .8) };
        e.pale = !e.baked && c.l > .8 && c.d < .14;  // whites and creams: sheets, pillows, piping
        seen.set(m, e); stats.push(e);
      }
      e.area += area; e.meshes.push(o);
    });
    if (!stats.length) return 0;
    stats.forEach(function (e) { e.score = e.area * (e.soft ? 1.6 : 1) * (e.pale ? .3 : 1) * (e.wood ? .5 : 1); });
    var main = stats.slice().sort(function (a, b) { return b.score - a.score; })[0];
    var base = valid(finish.color) ? finish.color : (main.baked ? '#d9c9a6' : '#' + main.mat.color.getHexString());
    var made = 0;
    function remake(e, color, patterned) {
      var opts = { side: e.mat.side }, col = color;
      if (patterned) {
        var t = kit.canvasTexture(paint(finish.pattern, color), 256, 256, [2, 2]);
        opts.map = t; col = '#ffffff';
      } else if (e.weave) opts.map = e.mat.map;
      else if (e.baked && !e.wood && tex.cloth) opts.map = tex.cloth;
      var m = kit.material(col, e.mat.roughness, opts);
      e.meshes.forEach(function (o) { o.material = m; });
      made++;
    }
    remake(main, base, /^(stripes|plaid|dots|floral)$/.test(String(finish.pattern || '')));
    // the parts that were the same hue as the main surface follow it (headboard cushion with the duvet)
    if (valid(finish.color) && !main.baked && main.hsl.s > .08) stats.forEach(function (e) {
      if (e === main || !e.soft || e.pale || e.baked || e.hsl.s <= .08) return;
      var dh = Math.abs(e.hsl.h - main.hsl.h); dh = Math.min(dh, 360 - dh);
      if (dh > 38) return;
      var dl = e.hsl.l - main.hsl.l;
      remake(e, dl >= 0 ? mix(base, '#ffffff', Math.min(.6, dl * 1.6)) : mix(base, '#000000', Math.min(.5, -dl * 1.6)), false);
    });
    return made;
  }

  // ---- 3D: what a room's walls, floor and rug take from the changed surfaces
  function roomLook(surfaces, room) { return (surfaces && surfaces[room]) || null; }
  function theme(base, look) {
    var wall = look && look.wall && valid(look.wall.color) ? look.wall.color : '';
    if (!wall) return base;
    return Object.assign({}, base, { wall: wall, side: mix(wall, '#6f6a60', .22) });
  }

  // ---- 2D: wash one piece with its colour (an SVG filter kept next to the piece)
  function svgFilter(item) {
    var f = item && item.finish;
    if (!f || !valid(f.color)) return null;
    var id = 'fin-' + String(item.id).replace(/[^a-zA-Z0-9_-]/g, '') + '-' + String(f.color).replace('#', '');
    return {
      id: id,
      def: '<filter id="' + id + '" x="-6%" y="-6%" width="112%" height="112%" color-interpolation-filters="sRGB"><feFlood flood-color="' + f.color + '" flood-opacity=".6"/><feComposite in2="SourceAlpha" operator="in" result="wash"/><feMerge><feMergeNode in="SourceGraphic"/><feMergeNode in="wash"/></feMerge></filter>'
    };
  }
  function swatch(finish, x, y, r) {
    if (!finish || !valid(finish.color)) return '';
    return '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + finish.color + '" stroke="#ffffff" stroke-width="2"/><circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="none" stroke="#5b525933" stroke-width=".8"/>';
  }

  // changes whenever something drawn from finishes or surfaces changed (scenes remount on it)
  function signature(items, surfaces) {
    var parts = [];
    (items || []).forEach(function (item) {
      if (item && item.finish) parts.push(item.id + ':' + (item.finish.color || '') + ':' + (item.finish.pattern || ''));
    });
    Object.keys(surfaces || {}).sort().forEach(function (room) {
      Object.keys(surfaces[room] || {}).sort().forEach(function (part) {
        var look = surfaces[room][part] || {};
        parts.push(room + '/' + part + ':' + (look.color || '') + ':' + (look.pattern || '') + ':' + (look.kind || ''));
      });
    });
    return parts.join('|');
  }

  root.SimLifeHomeFinish = { tint: tint, paint: paint, theme: theme, roomLook: roomLook, svgFilter: svgFilter, swatch: swatch, signature: signature, mix: mix, shown: shown, valid: valid };
})(window);
