// Shared illustrative palette, not a colorimetric transform. UV and IR use false color.
const wavelengthColor = (() => {
  const colors = [
    [380, '#8050ad'], [405, '#733cf0'], [450, '#2663f6'], [485, '#04b4e2'],
    [510, '#00ba8a'], [532, '#18b746'], [560, '#a5cb18'], [580, '#ffd000'],
    [600, '#ff9223'], [630, '#ef382a'], [700, '#bf1734'], [780, '#872448'],
  ];
  return (nm) => {
    const i = colors.findIndex(([n]) => n >= nm);
    if (i < 0) return colors.at(-1)[1];
    if (!i || colors[i][0] === nm) return colors[i][1];
    const [a, from] = colors[i - 1], [b, to] = colors[i];
    return '#' + [1, 3, 5].map((k) => {
      const lo = parseInt(from.slice(k, k + 2), 16);
      const hi = parseInt(to.slice(k, k + 2), 16);
      return Math.round(lo + (hi - lo) * (nm - a) / (b - a)).toString(16).padStart(2, '0');
    }).join('');
  };
})();

// Only used for catalog lenses without a drawable prescription.
function schematicLensProfile(subtype, f) {
  const hasF = Number.isFinite(f) && f !== 0;
  const negative = hasF ? f < 0 : subtype.startsWith('negative-');
  let glass, second;
  switch (subtype) {
    case 'plano-convex':
      glass = 'M-8-20H-4Q20 0-4 20H-8Z';
      break;
    case 'plano-concave':
      glass = 'M-9-20H11Q-8 0 11 20H-9Z';
      break;
    case 'bi-convex': case 'biconvex': case 'double-convex':
      glass = 'M-3-20H3Q22 0 3 20H-3Q-22 0-3-20Z';
      break;
    case 'bi-concave': case 'biconcave': case 'double-concave':
      glass = 'M-15-20H15Q-2 0 15 20H-15Q2 0-15-20Z';
      break;
    case 'meniscus': case 'positive-meniscus': case 'negative-meniscus':
      if (!hasF && subtype === 'meniscus') return '';
      glass = negative ? 'M-14-20H-2C15-10 15 10-2 20H-14C9 8 9-8-14-20Z'
        : 'M-11-20H-7C17-10 17 10-7 20H-11C-1 8-1-8-11-20Z';
      break;
    case 'achromatic-doublet': case 'positive-achromatic-doublet': case 'negative-achromatic-doublet':
    case 'positive-achromat': case 'positive-achromatic': case 'negative-achromatic':
    case 'achromatic': case 'cemented-achromat': case 'diode-laser-doublet':
      if (!hasF && !/^(positive|negative)-/.test(subtype)) return '';
      glass = negative ? 'M-16-20H16Q4 0 16 20H-16Q-2 0-16-20Z'
        : 'M-5-20H5Q23 0 5 20H-5Q-23 0-5-20Z';
      second = negative ? 'M-3-20H16Q4 0 16 20H-3Q11 0-3-20Z'
        : 'M-5-20H5Q23 0 5 20H-5Q13 0-5-20Z';
      break;
    default:
      return '';
  }
  return `<path d="${glass}"/>${second ? `<path fill="#a3bac8" d="${second}"/>` : ''}`;
}

// Self-contained catalog illustrations. All geometry and paint names are local;
// category and subtype only select drawings, never supply markup.
var opticArt = (() => {
  let sequence = 0;

  // Finishes run across the local axis of each part. Only emit the ones in use.
  const directions = {
    axial: 'x2="0" y2="1"',
    diagonal: 'x2=".82" y2="1"',
    rising: 'x1="0" y1="1" x2=".9" y2="0"',
    cross: 'x2="1" y2="0"',
    dome: 'cx=".43" cy=".41" r=".6" fx=".32" fy=".26"',
    bowl: 'cx=".56" cy=".61" r=".62" fx=".6" fy=".76"',
  };
  const finishes = {
    ice: ['dome', 'f9ffff e6fbff cdf5ff a9eaff 7ad7fa 42a9e0 1372b1'],
    hollow: ['bowl', 'f8ffff d6fbff b4f2ff 6ecceb 369ac9 14578b'],
    edge: ['axial', '8edcf6 f3ffff 64c8e5 337dbe 195b9c 31b9e2 93f8ff 1972a8 095384'],
    crystal: ['diagonal', '76cbe8 dbf7ff f6ffff bff4fe 8edbfa 51b6e4'],
    aqua: ['rising', '277da8 56cbe9 b5fdff 73dff3 438fd7'],
    indigo: ['diagonal', '343da8 498df0 9b9bff e5a8ff 7355ca'],
    violet: ['diagonal', '210e56 5c2cb2 ac5dfa f890eb dc36bd 7920a6 351161'],
    quartz: ['diagonal', '5364bd 9fb6fe e1fbff a3fff2 48cace 12798e'],
    smoke: ['rising', '091731 0c4160 23768b 23476a 100d30'],
    silver: ['diagonal', '6e849f b0c2d5 eff6fb ffffff c6d6e4 849bb3 526880 b4c9de f7fcff'],
    dish: ['bowl', 'ffffff dfeaf6 97aec5 506782 33465f 9fb4c7'],
    gold: ['bowl', 'fffcd3 ffd866 ffab2e d57a17 9e4a0a ffbf35 fff4ac'],
    brass: ['axial', 'a9580c ffc453 fffad3 f1bc51 b96816 79400e ffb843'],
    chrome: ['axial', '576a84 b8cddd f9feff b9ccde 7c90a7 46576f 1e2f44 6f889e d8e9f3 607389'],
    bevel: ['diagonal', 'fafcff 7b8fa3 364251 0a131f 596d87 acbfcc'],
    black: ['axial', '111926 384759 5a6a79 354250 202b39 131d29 090e17 070a10 223242 0c121d'],
    face: ['diagonal', '506174 2e3a49 101822 050911 202c3a'],
    deck: ['cross', '27313d 576577 354452 1d2835'],
    iris: ['bowl', '29c9e3 3445ba 401073 170932 060a23 6846c6 22215b'],
    grooves: ['cross', '53549b a281ee 68b9ff 65e1e7 b2f0ae fff6a3 ffaa96 d77ce1 6267b1'],
  };

  return function opticArt(category, subtype = '') {
    const prefix = `optic-${++sequence}-`;
    const defs = new Map();
    function paint(name) {
      if (name === 'none' || name.startsWith('#')) return name;
      const id = prefix + name;
      if (!defs.has(name)) {
        const [direction, colors] = finishes[name];
        const kind = direction === 'dome' || direction === 'bowl' ? 'radialGradient' : 'linearGradient';
        const stops = colors
          .split(' ')
          .map((color, i, all) => `<stop offset="${i / (all.length - 1)}" stop-color="#${color}"/>`)
          .join('');
        defs.set(name, `<${kind} id="${id}" ${directions[direction]}>${stops}</${kind}>`);
      }
      return `url(#${id})`;
    }

    const style = (fill, stroke = 'none', width = 1, opacity = 1) =>
      `fill="${paint(fill)}"` +
      (stroke === 'none' ? '' : ` stroke="${paint(stroke)}" stroke-width="${width}"`) +
      (opacity === 1 ? '' : ` opacity="${opacity}"`);
    const path = (d, ...ink) => `<path d="${d}" ${style(...ink)}/>`;
    const line = (d, ...ink) => path(d, 'none', ...ink);
    const oval = (x, y, rx, ry, ...ink) =>
      `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${ry}" ${style(...ink)}/>`;
    const ring = (r, ...ink) => oval(0, 0, r, r, ...ink);
    const group = (transform, content) => `<g transform="${transform}">${content}</g>`;
    const repeat = (n, draw) => Array.from({ length: n }, (_, i) => draw(i)).join('');
    const round = (x) => Math.round(x * 100) / 100;
    const white = '#fff',
      ink = '#09131f',
      blue = '#267bab';

    // Turned parts are built rear to front along +x. The end faces project to
    // ellipses with a common foreshortening k, including each groove and ridge.
    function tube(back, front, radius, material, k, ribs = 0) {
      const r = radius,
        a = round(k * r);
      const body = `M${back} ${-r}a${a} ${r} 0 0 0 0 ${2 * r}H${front}a${a} ${r} 0 0 0 0 ${-2 * r}Z`;
      const edge = material === 'edge' ? blue : material === 'chrome' ? '#465970' : ink;
      const flutes = repeat(ribs, (i) => {
        const angle = Math.PI * ((i + 1) / (ribs + 1) - 0.5);
        return `M${round(back - a * Math.cos(angle))} ${round(r * Math.sin(angle))}h${front - back}`;
      });
      return (
        path(body, material, edge, 0.8) +
        (ribs ? line(flutes, ink, 1, 0.7) + group('translate(0 -.6)', line(flutes, white, 0.5, 0.34)) : '') +
        oval(front, 0, a, r, material === 'black' ? 'face' : material, edge, 0.75)
      );
    }
    const threads = (x, count, pitch, r, k) =>
      line(
        repeat(count, (i) => `M${round(x + i * pitch)} ${-r}a${round(k * r)} ${r} 0 0 0 0 ${2 * r}`),
        ink,
        0.8,
        0.68,
      );

    function disk() {
      const mirror = category === 'mirror' || category === 'catalog-mirror';
      const filter = category === 'filter';
      const polar = category === 'polarizer';
      const mounted = polar || category === 'waveplate' || category === 'catalog-waveplate';
      const concave = typeof subtype === 'string' && subtype.includes('concave');
      const depth = mounted ? 14 : mirror ? 13 : filter ? 7 : 10;
      const k = mounted ? 0.8 : 0.745;
      const material = mounted || filter ? 'black' : mirror ? 'chrome' : 'edge';
      const coating = mirror
        ? concave
          ? 'dish'
          : 'silver'
        : filter
          ? 'violet'
          : polar
            ? 'smoke'
            : mounted
              ? 'quartz'
              : concave
                ? 'hollow'
                : 'ice';
      let body = tube(-depth, 0, 42, material, k, mounted ? 22 : 0);
      if (subtype === 'achromatic-doublet') body += threads(-5, 1, 0, 42, k);
      let bezel = '';
      if (mounted) {
        bezel =
          ring(41.6, 'face', 'bevel', 1.25) +
          ring(35, ink, '#778798', 0.8) +
          ring(33, 'bevel', '#02070e', 1.5) +
          ring(30.5, ink) +
          path('M-3-40H3L0-35Z M-3 40H3L0 35Z', '#ffca5c') +
          line('M-40 0h4 M36 0h4', '#d4e2ef', 1.4);
      }
      const bare = !mirror && !filter && !mounted;
      let face =
        ring(41.6, bare ? 'aqua' : 'bevel', bare ? '#7fdfff' : ink, 0.8) +
        ring(39.8, coating, bare ? '#ecffff' : '#bacada', 1.15);
      if (bare) {
        // The far rim shows through the clear substrate. The opposing glints
        // follow the curvature, not the straight reflections of a flat optic.
        face +=
          line('M-7-38C31-33 42 21 1 38', blue, 1.5, 0.38) +
          line('M-4-37C30-30 38 17 6 35', white, 1.3, 0.84) +
          path('M-35 4C-36-19-17-38 5-35C-15-32-24-23-35 4Z', white) +
          path('M-31 22Q-13 38 14 27Q-5 45-31 22Z', '#d6ffff') +
          path('M-25-10Q-17-29 7-29L0-20Q-13-19-25-10Z', white, 'none', 0, 0.68) +
          line('M21-30Q36-18 37-3', white, 1.5, 0.84) +
          oval(-26, -19, 2, 2.6, white);
      } else {
        if (polar)
          face += line(
            repeat(15, (i) => {
              const x = (i - 7) * 5,
                y = round(Math.sqrt(39 * 39 - x * x));
              return `M${x} ${-y}V${y}`;
            }),
            '#92edfc',
            1,
            0.42,
          );
        face +=
          path('M-39-2A39 39 0 0 1-17-35L37 12A39 39 0 0 1 24 30Z', white, 'none', 0, mirror ? 0.52 : 0.23) +
          path('M-12-37L-7-38L38 3L38 8Z', white, 'none', 0, 0.44) +
          line('M-36-12A38 38 0 0 1 6-37 M15 35A38 38 0 0 0 35 15', white, 1.5, 0.82);
      }
      return group(
        `translate(${60 + depth / 2} 51) rotate(${polar ? -15 : 26})`,
        body + group(`scale(${k} 1)`, bezel + (mounted ? group('scale(.69)', face) : face)),
      );
    }

    function cube() {
      return (
        path('M17 25L60 6L103 25V74L60 93L17 74Z', 'crystal', blue, 1.5) +
        path('M17 74L60 55L103 74L60 93Z', 'aqua') +
        path('M17 25L60 6L103 25L60 44Z', 'crystal', white) +
        path('M17 25L60 44V93L17 74Z', 'aqua', blue, 1, 0.76) +
        path('M103 25L60 44V93L103 74Z', 'indigo', blue, 1, 0.59) +
        path('M17 25L60 6L103 74L60 93Z', 'indigo', '#414abb', 1.1, 0.63) +
        path('M19 28L59 90V46Z', '#d9fbff', 'none', 0, 0.38) +
        line('M18 25L60 44L102 25 M60 44V92 M18 25L60 92L102 74 M61 7L102 73', white, 1.35, 0.9) +
        line('M21 31V71L54 86 M99 32V63 M26 24L60 9L95 24', '#deffff', 1.35, 0.9) +
        path('M63 46L82 37L63 76Z M22 30L31 34L22 51Z', white, 'none', 0, 0.47)
      );
    }

    function prism() {
      return (
        path('M10 70L42 27L83 9L111 70L70 90Z', 'crystal', blue, 1.4) +
        path('M10 70L51 50L111 70L70 90Z', 'aqua', blue, 0.8) +
        path('M42 27L83 9L111 70L70 90Z', 'aqua', blue) +
        path('M51 50L83 9L111 70Z', 'indigo', 'none', 0, 0.42) +
        path('M10 70L42 27L70 90Z', 'crystal', blue, 1.3) +
        path('M16 69L53 55L67 85Z', 'aqua', 'none', 0, 0.56) +
        path('M45 28L57 23L74 81Z M75 15L81 12L106 68Z', white, 'none', 0, 0.63) +
        line('M13 69L42 30L69 87L108 69 M44 28L81 12 M17 70L66 86 M75 85L104 71', white, 1.45)
      );
    }

    function plate(grating) {
      const edge = grating ? '#42506e' : blue;
      return group(
        'matrix(1 -.31 0 1 23 32)',
        path('M0 0L7-3H74V59L67 62H0Z', grating ? 'chrome' : 'aqua', edge, 1.3) +
          path('M0 0L7-3H74L67 0Z', 'silver', edge, 0.6) +
          path('M0 0H67V62H0Z', grating ? 'grooves' : 'crystal', edge, 1.1) +
          (grating
            ? line(
                repeat(30, (i) => `M${4 + i * 2} 3V59`),
                '#1f3157',
                0.75,
                0.55,
              )
            : line('M7 1V56H66', '#2d98c9', 1.6, 0.45)) +
          path('M3 32L29 2H46L3 51Z M8 60L57 2H63L14 60Z', white, 'none', 0, 0.45) +
          line('M2 60V2H65 M65 3V60H3 M69 2V58', white, 1.2, 0.85),
      );
    }

    function cylindrical() {
      return group(
        'matrix(1 -.52 0 1 60 60)',
        path('M-35-27H23C34-27 48-12 48 9H-10C-10-12-24-27-35-27Z', 'edge', blue, 1.3) +
          path('M-10 9H48V16H-10Z', 'aqua', blue) +
          path('M-48-9C-48-22-42-27-35-27C-24-27-10-12-10 9V16L-48-2Z', 'crystal', blue, 1.3) +
          path('M-46-8L-12 9L-12 13L-46-3Z', 'aqua') +
          path('M-25-23H31L37-18H-19Z M-15-6H43L44-3H-14Z', white, 'none', 0, 0.68) +
          line('M-46-11C-46-35-17-26-13 4 M-32-25H22 M-8 11H46', white, 1.5, 0.9),
      );
    }

    function asphere() {
      return group(
        'translate(63 46) rotate(-32)',
        tube(-16, -3, 40, 'edge', 0.55) +
          oval(-3, 0, 22, 40, 'crystal', blue) +
          oval(-3, 0, 20, 37, 'none', white, 1.3) +
          path('M-3-32C18-32 36-16 36 0S18 32-3 32C-27 32-27-32-3-32Z', 'ice', blue, 1.2) +
          line('M-4-31C18-29 18 28-4 31', blue, 1.1, 0.46) +
          path('M-15 3Q-14-31 9-26Q-7-21-15 3Z M9 28Q29 19 32 3Q32 20 9 28Z', white) +
          oval(16, -17, 5, 2.6, white),
      );
    }

    function offAxis() {
      return group(
        'translate(56 51) rotate(14)',
        path('M-17-35H24L-3 35H-17A24 35 0 0 1-17-35Z', 'chrome', '#43546a', 1.1) +
          line('M-12-34A24 35 0 0 0-12 34', white, 1.2, 0.8) +
          oval(-30, -3, 4, 5.4, ink, '#d5e5ee') +
          oval(-30, -2, 2.5, 3.2, 'face') +
          group(
            'matrix(1 0 -.38 1 11 0)',
            ring(35, 'bevel', '#596377') +
              ring(33, 'gold', '#fff4a4') +
              path('M-29-2Q-23-30 11-27Q-15-21-29-2Z M-21 19Q15 34 29-5Q22 36-21 19Z', '#fff4b8') +
              line('M-25 15Q-25-13-6-23', '#8c3c11', 1.3, 0.45),
          ),
      );
    }

    function aperture(radius, k) {
      return group(
        `scale(${k} 1) scale(${radius / 30})`,
        ring(30, 'face', 'bevel', 1.2) +
          ring(27, ink, '#51596d', 0.75) +
          ring(25, 'bevel') +
          ring(23.5, 'iris', '#01030d', 2) +
          ring(10, '#0a0823', '#9167e7', 0.7, 0.85) +
          path('M-18-5Q-13-22 7-17L-2-9Q-11-10-18-5Z', '#b79bff', 'none', 0, 0.85) +
          oval(-8, -10, 3.3, 2.2, white) +
          line('M5 18Q14 16 18 7', '#7ffbff', 1.7),
      );
    }

    function camera() {
      const k = 0.61;
      return group(
        'translate(60 49) rotate(24)',
        tube(-37, -28, 22, 'chrome', k) +
          threads(-35, 4, 2, 22, k) +
          tube(-29, -15, 29, 'black', k, 20) +
          tube(-15, 4, 28, 'black', k) +
          threads(-12, 2, 10, 28, k) +
          line('M-20-24v4 M-25-13h5 M-27-6h4 M-28 1h4', white, 1.2) +
          tube(0, 4, 31, 'brass', k) +
          tube(4, 25, 33, 'black', k, 27) +
          tube(25, 34, 32, 'black', k) +
          group('translate(34 0)', aperture(32, k)),
      );
    }

    function objective() {
      const k = 0.44;
      return group(
        'translate(60 52) rotate(55)',
        tube(-46, -34, 16, 'chrome', k) +
          threads(-45, 6, 2, 16, k) +
          tube(-35, -25, 22, 'black', k, 16) +
          tube(-25, 8, 21, 'chrome', k) +
          tube(5, 10, 21, 'brass', k) +
          tube(10, 16, 21, 'black', k) +
          path('M16-21L32-12V12L16 21A9.24 21 0 0 1 16-21Z', 'chrome', '#404b60') +
          tube(31, 38, 12, 'black', k) +
          tube(38, 43, 10, 'chrome', k) +
          group('translate(43 0)', aperture(9, k)),
      );
    }

    function collimator() {
      const k = 0.55;
      return group(
        'translate(64 49) rotate(30)',
        line('M-62 9Q-54 0-43 0H-30', '#c97008', 5) +
          line('M-62 8Q-54-1-43-1H-30', '#ffda4e', 3) +
          tube(-43, -30, 6, 'black', k) +
          tube(-33, -18, 10, 'chrome', k, 12) +
          tube(-18, -9, 8, 'brass', k) +
          threads(-17, 4, 2, 8, k) +
          tube(-11, 4, 15, 'black', k, 18) +
          tube(4, 36, 14, 'chrome', k) +
          threads(29, 3, 2, 14, k) +
          tube(35, 47, 16, 'black', k) +
          group('translate(47 0)', aperture(16, k)),
      );
    }

    function detector() {
      const k = 0.67;
      return group(
        'translate(63 50) rotate(25)',
        [-14, 0, 14].map((y) => group(`translate(0 ${y})`, tube(-54, -9, 2.2, 'brass', k))).join('') +
          tube(-11, -5, 35, 'chrome', k) +
          tube(-5, 22, 29, 'chrome', k) +
          group(
            'translate(22 0) scale(.67 1)',
            ring(28, 'silver') +
              ring(24, ink, 'bevel', 2) +
              ring(20, 'face', '#dbab5b', 1.4) +
              path('M-12-12H12V12H-12Z', 'indigo', '#f4c976', 1.4) +
              path('M-11-11H11L-11 6Z', '#80e9fd', 'none', 0, 0.6) +
              line('M-9 9H9V-9 M-16-4Q-12 0-9-4 M9 4Q14 0 16 4', '#ffe7a1', 1.2),
          ),
      );
    }

    function stage() {
      const tier = (y, h) =>
        group(
          `translate(0 ${y})`,
          path(`M9 34L52 14L94 33V${33 + h}L51 ${53 + h}L9 ${34 + h}Z`, 'face', ink) +
            path(`M9 34L51 53v${h}L9 ${34 + h}Z`, 'deck', ink) +
            path('M9 34L52 14L94 33L51 53Z', 'deck', '#16202c') +
            line('M10 34L51 53L93 33', '#99a9bb', 1.1),
        );
      return (
        tier(22, 12) +
        tier(13, 9) +
        tier(0, 14) +
        repeat(3, (i) =>
          repeat(3, (j) => {
            const x = 24 + i * 14 + j * 14,
              y = 34 - i * 6.5 + j * 6.5;
            return oval(x, y, 4.5, 2.35, ink, '#8191a2', 0.75) + oval(x, y + 0.7, 2.6, 1, '#28374b');
          }),
        ) +
        line('M16 49L45 62 M57 62L89 47', '#a7bccf', 1.4) +
        group(
          'translate(70 57) rotate(25)',
          tube(0, 13, 7, 'black', 0.45) +
            tube(12, 28, 5, 'chrome', 0.45) +
            threads(16, 5, 2, 5, 0.45) +
            tube(26, 43, 9, 'chrome', 0.45, 11) +
            tube(42, 45, 8, 'black', 0.45),
        )
      );
    }

    function mount() {
      return (
        oval(59, 84, 27, 7, 'black', ink) +
        oval(59, 81, 27, 6, 'deck', ink) +
        group('translate(59 81) rotate(-90)', tube(0, 23, 9, 'chrome', 0.32)) +
        group(
          'translate(64 39) rotate(10)',
          tube(-12, 0, 32, 'black', 0.78, 18) +
            group(
              'scale(.78 1)',
              ring(31, 'face', 'bevel') +
                ring(25, 'bevel', ink, 2) +
                ring(22, 'ice', ink, 2) +
                path('M-19-3Q-15-19 6-18L-4-10Z', white) +
                line('M-27 0h3 M24 0h3', ink, 3),
            ),
        )
      );
    }

    function draw() {
      switch (category) {
        case 'beamsplitter':
          return cube();
        case 'prism':
          return prism();
        case 'window':
          return plate(false);
        case 'grating':
          return plate(true);
        case 'cylindrical-lens':
          return cylindrical();
        case 'asphere':
          return asphere();
        case 'oap-mirror':
          return offAxis();
        case 'imaging-lens':
          return camera();
        case 'objective':
          return objective();
        case 'fiber-collimator':
          return collimator();
        case 'detector':
          return detector();
        case 'optomechanics':
          return typeof subtype === 'string' && /mount|holder/.test(subtype) ? mount() : stage();
        case 'lens':
        case 'catalog-lens':
        case 'mirror':
        case 'catalog-mirror':
        case 'waveplate':
        case 'catalog-waveplate':
        case 'polarizer':
        case 'filter':
        default:
          return disk();
      }
    }

    const part = draw();
    const shadow = `${prefix}shadow`;
    return (
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 100" aria-hidden="true" stroke-linejoin="round" stroke-linecap="round">` +
      `<defs>${[...defs.values()].join('')}<radialGradient id="${shadow}">` +
      '<stop stop-color="#183956" stop-opacity=".22"/><stop offset="1" stop-color="#183956" stop-opacity="0"/>' +
      `</radialGradient></defs><ellipse cx="60" cy="89" rx="44" ry="8" fill="url(#${shadow})"/>${part}</svg>`
    );
  };
})();
