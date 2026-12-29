/**
 * Edge refraction for glass surfaces.
 *
 * Chromium accepts an SVG filter as a backdrop filter. For each surface this
 * module draws a displacement map that bends the backdrop inward along the rim,
 * the way a convex glass edge does. Other browsers keep the plain blur.
 */

const SVG_NS = 'http://www.w3.org/2000/svg';
const NEUTRAL = 128;
const REDRAW_DELAY_MS = 90;

/** @typedef {{ bezel: number, strength: number, blur: number, saturate: number }} LensOptions */

/** @type {LensOptions} */
const DEFAULTS = { bezel: 18, strength: 46, blur: 9, saturate: 1.7 };

let sequence = 0;

/** @returns {boolean} */
export function lensSupported() {
  const brands = navigator.userAgentData?.brands ?? [];
  const chromium = brands.some((brand) => brand.brand === 'Chromium') || 'chrome' in window;
  const desktop = matchMedia('(hover: hover) and (pointer: fine)').matches;
  return chromium && desktop && CSS.supports('backdrop-filter', 'url(#lens)');
}

/**
 * Signed distance from a point to the edge of a rounded rectangle, positive
 * inside, together with the unit normal that points out of the shape.
 * @returns {[number, number, number]} distance, normalX, normalY
 */
export function roundedRectEdge(x, y, width, height, radius) {
  const cx = width / 2;
  const cy = height / 2;
  const dx = x - cx;
  const dy = y - cy;
  const qx = Math.abs(dx) - (cx - radius);
  const qy = Math.abs(dy) - (cy - radius);
  const sx = dx < 0 ? -1 : 1;
  const sy = dy < 0 ? -1 : 1;
  if (qx > 0 && qy > 0) {
    const length = Math.hypot(qx, qy) || 1;
    return [radius - length, (qx / length) * sx, (qy / length) * sy];
  }
  if (qx > qy) return [radius - qx, sx, 0];
  return [radius - qy, 0, sy];
}

/**
 * Draw the displacement map for one surface.
 * Red holds the horizontal shift and green the vertical shift, with 128 as
 * "no shift".
 * @returns {string} PNG data URL
 */
export function buildDisplacementMap(width, height, radius, bezel) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  const image = context.createImageData(width, height);
  const pixels = image.data;
  const rim = Math.max(1, Math.min(bezel, width / 2, height / 2));
  const corner = Math.min(radius, width / 2, height / 2);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const offset = (y * width + x) * 4;
      const [distance, nx, ny] = roundedRectEdge(x + 0.5, y + 0.5, width, height, corner);
      let shiftX = 0;
      let shiftY = 0;
      if (distance >= 0 && distance < rim) {
        // A circular bevel: flat at the inner boundary, steep at the edge.
        const t = 1 - distance / rim;
        const bend = 1 - Math.sqrt(1 - t * t);
        shiftX = -nx * bend;
        shiftY = -ny * bend;
      }
      pixels[offset] = NEUTRAL + shiftX * 127;
      pixels[offset + 1] = NEUTRAL + shiftY * 127;
      pixels[offset + 2] = NEUTRAL;
      pixels[offset + 3] = 255;
    }
  }
  context.putImageData(image, 0, 0);
  return canvas.toDataURL('image/png');
}

function svgElement(name, attributes) {
  const element = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
  return element;
}

/**
 * Give a surface an edge-refracting backdrop and keep the map in step with
 * the size of the surface.
 * @param {HTMLElement} surface
 * @param {SVGDefsElement} defs
 * @param {Partial<LensOptions>} [options]
 * @returns {() => void} detach function
 */
export function attachLens(surface, defs, options = {}) {
  const settings = { ...DEFAULTS, ...options };
  sequence += 1;
  const id = `lens-${sequence}`;
  const filter = svgElement('filter', {
    id,
    x: 0,
    y: 0,
    width: '100%',
    height: '100%',
    'color-interpolation-filters': 'sRGB',
  });
  const map = svgElement('feImage', { x: 0, y: 0, result: 'map', preserveAspectRatio: 'none' });
  const blur = svgElement('feGaussianBlur', { in: 'SourceGraphic', stdDeviation: settings.blur, result: 'soft' });
  const bend = svgElement('feDisplacementMap', {
    in: 'soft',
    in2: 'map',
    scale: settings.strength,
    xChannelSelector: 'R',
    yChannelSelector: 'G',
    result: 'bent',
  });
  const vivid = svgElement('feColorMatrix', { in: 'bent', type: 'saturate', values: settings.saturate });
  filter.append(map, blur, bend, vivid);
  defs.append(filter);

  let timer = 0;
  let lastKey = '';
  const redraw = () => {
    const width = Math.round(surface.offsetWidth);
    const height = Math.round(surface.offsetHeight);
    if (width < 2 || height < 2) return;
    const radius = parseFloat(getComputedStyle(surface).borderTopLeftRadius) || 0;
    const key = `${width}x${height}r${radius}`;
    if (key === lastKey) return;
    lastKey = key;
    map.setAttribute('width', String(width));
    map.setAttribute('height', String(height));
    map.setAttribute('href', buildDisplacementMap(width, height, radius, settings.bezel));
    surface.style.setProperty('--lens', `url(#${id})`);
    surface.classList.add('has-lens');
  };
  const observer = new ResizeObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(redraw, REDRAW_DELAY_MS);
  });
  observer.observe(surface);
  redraw();

  return () => {
    observer.disconnect();
    clearTimeout(timer);
    filter.remove();
    surface.classList.remove('has-lens');
    surface.style.removeProperty('--lens');
  };
}
