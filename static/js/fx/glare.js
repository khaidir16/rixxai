/**
 * Pointer-driven light on glass: a soft glare under the pointer, a rim
 * highlight that turns toward it, and a slight tilt on tiles.
 */

const MAX_TILT_DEG = 5;

/** Keep an angle continuous so that a transition never spins the long way round. */
function unwrap(/** @type {number} */ previous, /** @type {number} */ next) {
  let angle = next;
  while (angle - previous > 180) angle -= 360;
  while (angle - previous < -180) angle += 360;
  return angle;
}

export function initGlare() {
  if (!matchMedia('(hover: hover) and (pointer: fine)').matches) return;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  /** @type {HTMLElement | null} */
  let lit = null;
  /** @type {HTMLElement | null} */
  let tilted = null;
  let angle = 215;
  let frame = 0;
  let x = 0;
  let y = 0;
  /** @type {EventTarget | null} */
  let target = null;

  const release = () => {
    if (lit) {
      lit.style.setProperty('--glare', '0');
      lit.style.removeProperty('--rim-angle');
      lit = null;
    }
    if (tilted) {
      tilted.style.removeProperty('--tilt-x');
      tilted.style.removeProperty('--tilt-y');
      tilted = null;
    }
  };

  const update = () => {
    frame = 0;
    const element = target instanceof Element ? target : null;
    const surface = /** @type {HTMLElement | null} */ (element?.closest('[data-glare]') ?? null);
    const tile = /** @type {HTMLElement | null} */ (element?.closest('[data-tilt]') ?? null);
    if (surface !== lit || tile !== tilted) release();
    if (surface) {
      const box = surface.getBoundingClientRect();
      const fromTop = (Math.atan2(x - (box.left + box.width / 2), -(y - (box.top + box.height / 2))) * 180) / Math.PI;
      angle = unwrap(angle, fromTop);
      surface.style.setProperty('--gx', `${x - box.left}px`);
      surface.style.setProperty('--gy', `${y - box.top}px`);
      surface.style.setProperty('--glare', '1');
      surface.style.setProperty('--rim-angle', `${angle}deg`);
      lit = surface;
    }
    if (tile) {
      const box = tile.getBoundingClientRect();
      const px = (x - box.left) / box.width - 0.5;
      const py = (y - box.top) / box.height - 0.5;
      tile.style.setProperty('--tilt-x', `${(-py * MAX_TILT_DEG * 2).toFixed(2)}deg`);
      tile.style.setProperty('--tilt-y', `${(px * MAX_TILT_DEG * 2).toFixed(2)}deg`);
      tilted = tile;
    }
  };

  document.addEventListener(
    'pointermove',
    (event) => {
      x = event.clientX;
      y = event.clientY;
      target = event.target;
      if (!frame) frame = requestAnimationFrame(update);
    },
    { passive: true },
  );
  document.addEventListener('pointerleave', release);
}
