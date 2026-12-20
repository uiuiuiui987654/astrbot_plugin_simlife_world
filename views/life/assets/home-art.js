/* What a frame at home shows once she has changed it (「把月亮挂画换成我俩的合照」).
   The plugin sends `item.art` = {title, content, motif, kind, palette, seed, image?}; this file
   turns a motif into a short list of shapes in 0..1 coordinates and draws that list twice:
   on a canvas (the texture of the 3D frame) and as SVG (the flat plan and the item cards).
   When the drawing service has painted a real picture (`art.image` is its stamp), that picture
   replaces the drawn motif as soon as it is loaded. */
(function (root) {
  'use strict';
  var PI = Math.PI, SKIN = '#f6dcc8', WHITE = '#fffdf8', INK = '#4c4a50';
  var images = {}; // item id -> {stamp, url, el, ready}

  function rnd(seed, i) { var x = Math.sin((seed + 1) * 12.9898 + i * 78.233) * 43758.5453; return x - Math.floor(x); }
  function pal(art) {
    var p = (art && art.palette) || [];
    return [p[0] || '#f3ead9', p[1] || '#c8abc2', p[2] || '#94b3a1', p[3] || '#e3c27a', p[4] || '#7fb3e6'];
  }
  // one person from the chest up: x centre, y of the chin line, size, hair and clothes colours
  function person(out, x, y, s, hair, cloth, longHair) {
    if (longHair) out.push(['ellipse', x, y + s * .28, s * .3, s * .62, hair]);
    out.push(['ellipse', x, y + s * 1.02, s * .52, s * .5, cloth]);
    out.push(['rect', x - s * .09, y + s * .3, s * .18, s * .22, SKIN]);
    out.push(['circle', x, y, s * .58, SKIN]);
    out.push(['ellipse', x, y - s * .2, s * .34, s * .24, hair]);
    if (!longHair) out.push(['rect', x - s * .33, y - s * .22, s * .66, s * .14, hair]);
    out.push(['circle', x - s * .11, y + s * .04, s * .05, INK], ['circle', x + s * .11, y + s * .04, s * .05, INK]);
    out.push(['line', [x - s * .08, y + s * .17, x, y + s * .21, x + s * .08, y + s * .17], '#c9837d', .02]);
  }
  function hills(out, color, base, amp, seed) {
    var pts = [0, 1], n = 6;
    for (var i = 0; i <= n; i++) pts.push(i / n, base - amp * (.4 + .6 * rnd(seed, i + 3)) * (i % 2 ? 1 : .55));
    pts.push(1, 1); out.push(['poly', pts, color]);
  }
  var MOTIFS = {
    couple: function (o, P, s) {
      o.push(['rect', 0, .7, 1, .3, P[3]], ['circle', .5, .2, .05, P[1]], ['circle', .46, .17, .04, P[1]], ['circle', .54, .17, .04, P[1]], ['poly', [.42, .19, .58, .19, .5, .3], P[1]]);
      person(o, .35, .48, .3, P[1] === '#e9b9b0' ? '#d9d3e6' : P[1], '#f4efe6', true);
      person(o, .66, .45, .31, P[4], P[2], false);
    },
    portrait: function (o, P, s) {
      o.push(['circle', .5, .42, .62, P[2] + '66'], ['rect', 0, .78, 1, .22, P[3] + 'aa']);
      person(o, .5, .46, .36, P[1], WHITE, true);
    },
    cat: function (o, P, s) {
      o.push(['rect', 0, .74, 1, .26, P[3]], ['ellipse', .52, .68, .26, .2, P[1]], ['line', [.76, .7, .88, .56, .84, .42], P[1], .05]);
      o.push(['poly', [.3, .34, .34, .16, .44, .3], P[1]], ['poly', [.56, .3, .66, .16, .7, .34], P[1]], ['circle', .5, .42, .36, P[1]]);
      o.push(['ellipse', .5, .5, .1, .07, P[4]], ['circle', .42, .4, .045, INK], ['circle', .58, .4, .045, INK], ['poly', [.47, .47, .53, .47, .5, .51], '#d98f8a']);
      o.push(['line', [.3, .46, .16, .43], INK, .012], ['line', [.7, .46, .84, .43], INK, .012]);
    },
    dog: function (o, P, s) {
      o.push(['rect', 0, .76, 1, .24, P[3]], ['ellipse', .5, .72, .24, .2, P[1]], ['circle', .5, .42, .36, P[1]]);
      o.push(['ellipse', .3, .44, .08, .2, P[2]], ['ellipse', .7, .44, .08, .2, P[2]], ['ellipse', .5, .52, .13, .1, P[4]]);
      o.push(['circle', .42, .38, .045, INK], ['circle', .58, .38, .045, INK], ['ellipse', .5, .48, .045, .03, INK], ['ellipse', .5, .59, .035, .05, '#e39a96']);
    },
    whale: function (o, P, s) {
      o.push(['rect', 0, .4, 1, .6, P[1]], ['rect', 0, .7, 1, .3, P[2]], ['ellipse', .46, .62, .3, .17, P[2]], ['ellipse', .44, .68, .22, .07, P[3]]);
      o.push(['poly', [.72, .6, .92, .46, .88, .62, .93, .76], P[2]], ['circle', .3, .58, .03, WHITE], ['circle', .3, .58, .015, INK]);
      o.push(['line', [.4, .44, .38, .3, .32, .24], P[4], .02], ['line', [.4, .44, .43, .3, .5, .25], P[4], .02]);
      o.push(['line', [.05, .42, .2, .39, .35, .42], WHITE, .012], ['line', [.6, .41, .78, .38, .95, .41], WHITE, .012]);
    },
    night: function (o, P, s) {
      var mx = .58 + (rnd(s, 1) - .5) * .2;
      o.push(['circle', mx, .34, .5, P[2]], ['circle', mx + .1, .29, .44, P[0]]);
      for (var i = 0; i < 9; i++) o.push(['circle', .08 + rnd(s, i) * .84, .08 + rnd(s, i + 20) * .5, .02 + rnd(s, i + 40) * .025, i % 3 ? P[4] : P[2]]);
      hills(o, P[1], .78, .2, s); hills(o, P[3] + '88', .9, .12, s + 5);
    },
    sun: function (o, P, s) {
      o.push(['rect', 0, .3, 1, .3, P[1] + 'cc'], ['circle', .5 + (rnd(s, 2) - .5) * .3, .56, .34, P[4]], ['rect', 0, .6, 1, .4, P[3]], ['rect', 0, .6, 1, .06, P[2] + 'aa']);
      for (var i = 0; i < 4; i++) o.push(['line', [.3 + i * .04, .68 + i * .07, .7 - i * .04, .68 + i * .07], P[4], .018]);
    },
    snow: function (o, P, s) {
      o.push(['poly', [0, .8, .3, .3, .6, .8], P[2]], ['poly', [.22, .44, .3, .3, .38, .44, .33, .4, .3, .46, .27, .4], P[3]]);
      o.push(['poly', [.4, .82, .7, .22, 1, .82], P[4]], ['poly', [.6, .42, .7, .22, .8, .42, .74, .37, .7, .44, .66, .37], P[3]], ['rect', 0, .76, 1, .24, P[3]]);
      for (var i = 0; i < 12; i++) o.push(['circle', rnd(s, i), rnd(s, i + 30) * .7, .022, P[3]]);
    },
    flower: function (o, P, s) {
      o.push(['rect', 0, .82, 1, .18, P[4] + '55'], ['poly', [.4, .62, .6, .62, .56, .9, .44, .9], P[4]]);
      [[.5, .22, 0], [.3, .34, 1], [.7, .32, 2]].forEach(function (f) {
        o.push(['line', [.5, .64, f[0], f[1]], P[3], .022]);
        for (var k = 0; k < 6; k++) o.push(['circle', f[0] + Math.cos(k * PI / 3) * .075, f[1] + Math.sin(k * PI / 3) * .075 * 1.1, .085, f[2] === 1 ? P[2] : P[1]]);
        o.push(['circle', f[0], f[1], .07, f[2] === 1 ? P[1] : P[2]]);
      });
      o.push(['ellipse', .38, .52, .07, .03, P[3]], ['ellipse', .62, .5, .07, .03, P[3]]);
    },
    tree: function (o, P, s) {
      o.push(['rect', 0, .78, 1, .22, P[4]], ['rect', .46, .5, .08, .32, P[3]], ['circle', .5, .36, .46, P[1]], ['circle', .36, .44, .3, P[2]], ['circle', .64, .3, .28, P[2] + 'cc'], ['circle', .52, .24, .2, P[1]]);
    },
    mountain: function (o, P, s) {
      o.push(['circle', .76, .24, .16, P[3]], ['poly', [0, .82, .34, .3, .62, .82], P[2]], ['poly', [.36, .82, .7, .4, 1, .82], P[1]], ['rect', 0, .78, 1, .22, P[4]]);
      o.push(['line', [.1, .98, .34, .88, .5, .92, .78, .84, .96, .88], P[0], .03]);
    },
    sea: function (o, P, s) {
      o.push(['circle', .74, .22, .15, P[3]], ['rect', 0, .44, 1, .34, P[1]], ['rect', 0, .56, 1, .22, P[2]], ['poly', [0, .8, .3, .76, .62, .8, 1, .75, 1, 1, 0, 1], P[3]]);
      for (var i = 0; i < 3; i++) o.push(['line', [.08 + i * .12, .5 + i * .08, .26 + i * .12, .48 + i * .08, .44 + i * .12, .5 + i * .08], P[4], .014]);
    },
    city: function (o, P, s) {
      o.push(['circle', .8, .2, .12, P[3]]);
      for (var i = 0; i < 6; i++) {
        var w = .12 + rnd(s, i) * .06, h = .3 + rnd(s, i + 9) * .38, x = i * .17 - .02;
        o.push(['rect', x, 1 - h, w, h, i % 2 ? P[1] : P[2]]);
        for (var k = 0; k < 3; k++) o.push(['rect', x + w * .25, 1 - h + .06 + k * .11, w * .2, .04, P[3]], ['rect', x + w * .6, 1 - h + .06 + k * .11, w * .2, .04, rnd(s, i * 3 + k) > .5 ? P[3] : P[4]]);
      }
    },
    food: function (o, P, s) {
      o.push(['rect', 0, .7, 1, .3, P[4] + '88'], ['ellipse', .5, .76, .4, .1, WHITE], ['poly', [.28, .74, .72, .74, .68, .46, .32, .46], P[3]], ['rect', .3, .56, .4, .05, WHITE]);
      o.push(['ellipse', .5, .46, .2, .05, WHITE], ['circle', .5, .36, .09, P[1]], ['line', [.5, .3, .54, .2], P[2], .016]);
    },
    text: function (o, P, s) {
      for (var i = 0; i < 4; i++) o.push(['line', [.24 + i * .17, .14, .24 + i * .17, .2 + rnd(s, i) * .12, .22 + i * .17 + rnd(s, i + 5) * .05, .5 + rnd(s, i + 9) * .3], P[1], .045]);
      o.push(['rect', .74, .76, .12, .12, P[2]]);
    },
    photo: function (o, P, s) {
      o.push(['circle', .72, .26, .14, P[3]]); hills(o, P[2], .62, .26, s); hills(o, P[1], .8, .18, s + 7);
    },
    abstract: function (o, P, s) {
      for (var i = 0; i < 5; i++) o.push(['ellipse', .2 + rnd(s, i) * .6, .2 + rnd(s, i + 11) * .55, .12 + rnd(s, i + 22) * .1, .09 + rnd(s, i + 33) * .1, P[1 + i % 4]]);
      o.push(['rect', 0, .74, 1, .26, P[4] + '99']);
    }
  };
  function shapes(art) {
    var P = pal(art), out = [['rect', 0, 0, 1, 1, P[0]]];
    (MOTIFS[art && art.motif] || MOTIFS.abstract)(out, P, Number(art && art.seed) || 0);
    if (art && art.kind === 'photo') out.push(['rect', 0, 0, 1, .05, WHITE], ['rect', 0, .93, 1, .07, WHITE], ['rect', 0, 0, .05, 1, WHITE], ['rect', .95, 0, .05, 1, WHITE]);
    return out;
  }

  function imageOf(id, art) {
    var entry = images[id];
    return entry && entry.ready && art && String(art.image || '') === entry.stamp ? entry : null;
  }
  // ---------------------------------------------------------------- canvas (3D frame texture)
  function draw(ctx, w, h, art, id) {
    var real = imageOf(id, art);
    if (real) {
      var iw = real.el.naturalWidth || 1, ih = real.el.naturalHeight || 1, scale = Math.max(w / iw, h / ih);
      ctx.drawImage(real.el, (w - iw * scale) / 2, (h - ih * scale) / 2, iw * scale, ih * scale);
      return;
    }
    var m = Math.min(w, h);
    shapes(art).forEach(function (s) {
      ctx.fillStyle = ctx.strokeStyle = s[s.length - (s[0] === 'line' ? 2 : 1)];
      ctx.beginPath();
      if (s[0] === 'rect') ctx.rect(s[1] * w, s[2] * h, s[3] * w, s[4] * h);
      else if (s[0] === 'circle') ctx.arc(s[1] * w, s[2] * h, s[3] * m / 2, 0, PI * 2);
      else if (s[0] === 'ellipse') ctx.ellipse(s[1] * w, s[2] * h, s[3] * w, s[4] * h, 0, 0, PI * 2);
      else { for (var i = 0; i < s[1].length; i += 2) ctx[i ? 'lineTo' : 'moveTo'](s[1][i] * w, s[1][i + 1] * h); }
      if (s[0] === 'line') { ctx.lineWidth = Math.max(1, s[3] * m); ctx.lineCap = ctx.lineJoin = 'round'; ctx.stroke(); }
      else { if (s[0] === 'poly') ctx.closePath(); ctx.fill(); }
    });
  }
  function paint(art, id) { return function (ctx, w, h) { draw(ctx, w, h, art, id); }; }

  // ---------------------------------------------------------------- SVG (plan, item cards)
  var clipCount = 0;
  function n(v) { return Math.round(v * 100) / 100; }
  function svg(art, x, y, w, h, id) {
    var clip = 'home-art-clip-' + (++clipCount), m = Math.min(w, h), real = imageOf(id, art), body = '';
    if (real) body = '<image href="' + real.url + '" x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" preserveAspectRatio="xMidYMid slice"/>';
    else shapes(art).forEach(function (s) {
      if (s[0] === 'rect') body += '<rect x="' + n(x + s[1] * w) + '" y="' + n(y + s[2] * h) + '" width="' + n(s[3] * w) + '" height="' + n(s[4] * h) + '" fill="' + s[5] + '"/>';
      else if (s[0] === 'circle') body += '<circle cx="' + n(x + s[1] * w) + '" cy="' + n(y + s[2] * h) + '" r="' + n(s[3] * m / 2) + '" fill="' + s[4] + '"/>';
      else if (s[0] === 'ellipse') body += '<ellipse cx="' + n(x + s[1] * w) + '" cy="' + n(y + s[2] * h) + '" rx="' + n(s[3] * w) + '" ry="' + n(s[4] * h) + '" fill="' + s[5] + '"/>';
      else {
        var d = '';
        for (var i = 0; i < s[1].length; i += 2) d += (i ? 'L' : 'M') + n(x + s[1][i] * w) + ' ' + n(y + s[1][i + 1] * h);
        body += s[0] === 'line'
          ? '<path d="' + d + '" fill="none" stroke="' + s[2] + '" stroke-width="' + n(Math.max(.6, s[3] * m)) + '" stroke-linecap="round" stroke-linejoin="round"/>'
          : '<path d="' + d + 'Z" fill="' + s[2] + '"/>';
      }
    });
    return '<clipPath id="' + clip + '"><rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx=".5"/></clipPath><g clip-path="url(#' + clip + ')">' + body + '</g>';
  }

  // ---------------------------------------------------------------- real pictures
  /* `load(id, stamp)` resolves to a data URL; `done` runs once the picture can be drawn. */
  function ensureImage(id, art, load, done) {
    var stamp = String((art && art.image) || '');
    if (!stamp) { delete images[id]; return; }
    var entry = images[id];
    if (entry && entry.stamp === stamp) return;
    entry = images[id] = { stamp: stamp, url: '', el: null, ready: false };
    Promise.resolve(load(id, stamp)).then(function (url) {
      if (!url || images[id] !== entry) return;
      var el = new Image();
      el.onload = function () { if (images[id] !== entry) return; entry.el = el; entry.url = url; entry.ready = true; if (done) done(id); };
      el.src = url;
    }).catch(function () { if (images[id] === entry) delete images[id]; });
  }
  function signature(items) {
    return (items || []).filter(function (item) { return item && item.art; }).map(function (item) {
      var a = item.art;
      return [item.id, a.content, a.motif, a.changed_at, a.image || '', imageOf(item.id, a) ? 'img' : ''].join(':');
    }).join('|');
  }
  root.SimLifeHomeArt = { shapes: shapes, draw: draw, paint: paint, svg: svg, ensureImage: ensureImage, signature: signature };
})(window);
