/**
 * The light field behind the app: slow currents of dusk light with caustic
 * filaments, drawn by one fragment shader. The field moves faster while an
 * answer is streaming.
 */

const VERTEX = `
attribute vec2 a_position;
void main() {
  gl_Position = vec4(a_position, 0.0, 1.0);
}`;

const FRAGMENT = `
precision highp float;
uniform vec2 u_res;
uniform float u_time;
uniform vec2 u_pointer;
uniform float u_energy;
uniform float u_light;
uniform vec3 u_ground;
uniform vec3 u_deep;
uniform vec3 u_sea;
uniform vec3 u_coral;
uniform vec3 u_sun;

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
  float value = 0.0;
  float amplitude = 0.5;
  mat2 turn = mat2(1.6, 1.2, -1.2, 1.6);
  for (int i = 0; i < 4; i++) {
    value += amplitude * noise(p);
    p = turn * p;
    amplitude *= 0.5;
  }
  return value;
}

void main() {
  vec2 uv = gl_FragCoord.xy / u_res;
  float aspect = u_res.x / u_res.y;
  vec2 p = vec2(uv.x * aspect, uv.y);
  vec2 drift = (u_pointer - 0.5) * 0.22;
  float t = u_time;

  vec2 q = vec2(fbm(p * 1.3 + vec2(0.0, t * 0.06)), fbm(p * 1.3 + vec2(5.2, -t * 0.05)));
  vec2 r = vec2(fbm(p * 1.7 + 3.0 * q + vec2(1.7, 9.2) + t * 0.04),
                fbm(p * 1.7 + 3.0 * q + vec2(8.3, 2.8) - t * 0.035));
  float field = fbm(p * 1.5 + 2.6 * r + drift);

  vec2 sunAt = vec2(0.87 * aspect, 0.93) + drift * vec2(0.4, -0.3);
  float sun = exp(-length((p - sunAt) * vec2(1.0, 1.3)) * 1.55);
  float sea = exp(-length((p - vec2(0.04 * aspect, 0.0)) * vec2(0.8, 1.25)) * 1.4);

  vec3 color = u_ground;
  color = mix(color, u_deep, smoothstep(0.2, 0.9, field) * 0.7);
  color = mix(color, u_sea, sea * (0.5 + 0.5 * r.x));
  color = mix(color, u_coral, sun * smoothstep(0.2, 0.8, q.y + 0.2) * 0.85);
  color = mix(color, u_sun, pow(sun, 1.5) * (0.72 + 0.28 * field));

  float ridgeA = 1.0 - abs(2.0 * fbm(p * 3.2 + 4.0 * r + t * 0.09) - 1.0);
  float ridgeB = 1.0 - abs(2.0 * fbm(p * 4.1 - 3.0 * q - t * 0.07) - 1.0);
  float caustic = pow(ridgeA * ridgeB, 3.6) * (0.8 + 0.9 * u_energy);
  vec3 glint = mix(mix(u_sea, u_sun, clamp(sun * 1.6, 0.0, 1.0)), vec3(1.0), u_light);
  color += glint * caustic * mix(0.75, 0.5, u_light) * (0.34 + sea + sun);

  color += (hash(gl_FragCoord.xy + fract(t)) - 0.5) / 255.0;
  gl_FragColor = vec4(color, 1.0);
}`;

/** Colors per theme, as sRGB triples in the 0 to 1 range. */
const PALETTES = {
  dark: {
    light: 0,
    ground: [0.027, 0.09, 0.13],
    deep: [0.04, 0.24, 0.31],
    sea: [0.09, 0.54, 0.6],
    coral: [0.89, 0.36, 0.3],
    sun: [0.98, 0.66, 0.34],
  },
  light: {
    light: 1,
    ground: [0.9, 0.945, 0.957],
    deep: [0.7, 0.87, 0.9],
    sea: [0.36, 0.76, 0.82],
    coral: [1.0, 0.6, 0.5],
    sun: [1.0, 0.79, 0.5],
  },
};

const LONG_SIDE_PX = 880;
const FRAME_MS = 1000 / 30;
const BUSY_SPEED = 2.4;
// A device that averages more than this per frame, in two runs in a row, cannot afford the animation.
const SLOW_FRAME_MS = 55;
const SLOW_SAMPLE_FRAMES = 24;

/**
 * @param {WebGLRenderingContext} gl
 * @param {number} type
 * @param {string} source
 * @returns {WebGLShader}
 */
function compile(gl, type, source) {
  const shader = gl.createShader(type);
  if (!shader) throw new Error('Shader tidak bisa dibuat');
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    throw new Error(gl.getShaderInfoLog(shader) ?? 'Shader gagal dikompilasi');
  }
  return shader;
}

/**
 * Start the backdrop. Returns null where WebGL is missing, in which case the
 * CSS gradient under the canvas stays visible.
 * @param {HTMLCanvasElement} canvas
 * @param {() => void} [onSlow] Called once when the device proves too slow and the field goes still.
 * @returns {{ setBusy: (busy: boolean) => void, refresh: () => void } | null}
 */
export function startBackdrop(canvas, onSlow) {
  const gl = canvas.getContext('webgl', { antialias: false, alpha: false, powerPreference: 'low-power' });
  if (!gl) return null;
  let program;
  try {
    program = gl.createProgram();
    if (!program) return null;
    gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAGMENT));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  } catch {
    return null;
  }
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const position = gl.getAttribLocation(program, 'a_position');
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);

  const uniform = (/** @type {string} */ name) => gl.getUniformLocation(program, name);
  const locations = {
    res: uniform('u_res'),
    time: uniform('u_time'),
    pointer: uniform('u_pointer'),
    energy: uniform('u_energy'),
    light: uniform('u_light'),
    ground: uniform('u_ground'),
    deep: uniform('u_deep'),
    sea: uniform('u_sea'),
    coral: uniform('u_coral'),
    sun: uniform('u_sun'),
  };

  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const pointer = { x: 0.5, y: 0.5, targetX: 0.5, targetY: 0.5 };
  let time = Math.random() * 40;
  let energy = 0;
  let busy = false;
  let lastFrame = 0;
  let frame = 0;
  let still = false;
  let sampledFrames = 0;
  let sampledMs = 0;
  let slowRuns = 0;

  const resize = () => {
    const scale = Math.min(1, LONG_SIDE_PX / Math.max(innerWidth, innerHeight));
    const width = Math.max(2, Math.round(innerWidth * scale));
    const height = Math.max(2, Math.round(innerHeight * scale));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
      gl.viewport(0, 0, width, height);
    }
  };

  const draw = () => {
    const theme = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
    const palette = PALETTES[theme];
    gl.uniform2f(locations.res, canvas.width, canvas.height);
    gl.uniform1f(locations.time, time);
    gl.uniform2f(locations.pointer, pointer.x, 1 - pointer.y);
    gl.uniform1f(locations.energy, energy);
    gl.uniform1f(locations.light, palette.light);
    gl.uniform3fv(locations.ground, palette.ground);
    gl.uniform3fv(locations.deep, palette.deep);
    gl.uniform3fv(locations.sea, palette.sea);
    gl.uniform3fv(locations.coral, palette.coral);
    gl.uniform3fv(locations.sun, palette.sun);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };

  const tick = (/** @type {number} */ now) => {
    frame = requestAnimationFrame(tick);
    const elapsed = now - lastFrame;
    if (elapsed < FRAME_MS) return;
    // The first frame after a pause has no meaningful duration.
    if (lastFrame > 0) {
      sampledFrames += 1;
      sampledMs += elapsed;
      if (sampledFrames >= SLOW_SAMPLE_FRAMES) {
        slowRuns = sampledMs / sampledFrames > SLOW_FRAME_MS ? slowRuns + 1 : 0;
        if (slowRuns >= 2) {
          still = true;
          cancelAnimationFrame(frame);
          frame = 0;
          draw();
          onSlow?.();
          return;
        }
        sampledFrames = 0;
        sampledMs = 0;
      }
    }
    lastFrame = now;
    const step = Math.min(elapsed, 100) / 1000;
    energy += ((busy ? 1 : 0) - energy) * Math.min(1, step * 2.5);
    time += step * (1 + energy * BUSY_SPEED);
    pointer.x += (pointer.targetX - pointer.x) * Math.min(1, step * 3);
    pointer.y += (pointer.targetY - pointer.y) * Math.min(1, step * 3);
    draw();
  };

  const sync = () => {
    cancelAnimationFrame(frame);
    frame = 0;
    if (document.hidden) return;
    if (reducedMotion.matches || still) {
      draw();
      return;
    }
    lastFrame = 0;
    sampledFrames = 0;
    sampledMs = 0;
    frame = requestAnimationFrame(tick);
  };

  addEventListener('resize', () => {
    resize();
    if (!frame) draw();
  });
  addEventListener(
    'pointermove',
    (event) => {
      pointer.targetX = event.clientX / innerWidth;
      pointer.targetY = event.clientY / innerHeight;
    },
    { passive: true },
  );
  document.addEventListener('visibilitychange', sync);
  reducedMotion.addEventListener('change', sync);
  canvas.addEventListener('webglcontextlost', (event) => {
    event.preventDefault();
    cancelAnimationFrame(frame);
    frame = 0;
    canvas.classList.remove('is-live');
  });

  resize();
  draw();
  canvas.classList.add('is-live');
  sync();

  return {
    setBusy(next) {
      busy = next;
    },
    refresh() {
      if (!frame) draw();
    },
  };
}
