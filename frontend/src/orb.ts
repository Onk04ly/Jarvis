import * as THREE from "three";

export type OrbState = "idle" | "listening" | "thinking" | "speaking";

interface StateTargets {
  radius: number;
  speed: number;
  brightness: number;
  size: number;
  lines: number;
  electrons: number;
}

const STATE_TARGETS: Record<OrbState, StateTargets> = {
  idle:      { radius: 28, speed: 0.2, brightness: 0.5, size: 0.35, lines: 0.15, electrons: 0 },
  listening: { radius: 22, speed: 0.3, brightness: 0.65, size: 0.4,  lines: 0.4,  electrons: 0 },
  thinking:  { radius: 16, speed: 0.5, brightness: 0.7, size: 0.3,  lines: 1.0,  electrons: 0.015 },
  speaking:  { radius: 18, speed: 0.2, brightness: 0.7, size: 0.4,  lines: 0.8,  electrons: 0 },
};

const COLOR_MAP: Record<string, THREE.Color> = {
  thinking: new THREE.Color("#6ec4ff"),
  speaking: new THREE.Color("#5ab8f0"),
  default:  new THREE.Color("#4ca8e8"),
};

const N_PARTICLES = 2000;
const MAX_SEGMENTS = 8000;
const MAX_ELECTRONS = 200;

interface Electron {
  startPos: THREE.Vector3;
  endPos: THREE.Vector3;
  t: number;
  speed: number;
}

export interface Orb {
  setState(state: OrbState): void;
  setAnalyser(analyser: AnalyserNode): void;
  dispose(): void;
}

export function createOrb(canvas: HTMLCanvasElement): Orb {
  // ── Renderer ───────────────────────────────────────────────────────────────
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
  renderer.setPixelRatio(window.devicePixelRatio);
  renderer.setClearColor(0x050508, 1);
  renderer.setSize(window.innerWidth, window.innerHeight);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 1, 1000);
  camera.position.z = 80;

  // ── Particles ──────────────────────────────────────────────────────────────
  const positions = new Float32Array(N_PARTICLES * 3);
  const velocities = new Float32Array(N_PARTICLES * 3);
  const phases = new Float32Array(N_PARTICLES);

  for (let i = 0; i < N_PARTICLES; i++) {
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.acos(2 * Math.random() - 1);
    const r = Math.pow(Math.random(), 0.5) * 25;
    positions[i * 3]     = r * Math.sin(phi) * Math.cos(theta);
    positions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
    positions[i * 3 + 2] = r * Math.cos(phi);
    phases[i] = Math.random() * 1000;
  }

  const particleGeo = new THREE.BufferGeometry();
  particleGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));

  const particleMat = new THREE.PointsMaterial({
    color: new THREE.Color("#4ca8e8"),
    size: 0.4,
    transparent: true,
    opacity: 0.6,
    sizeAttenuation: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });

  const particles = new THREE.Points(particleGeo, particleMat);
  scene.add(particles);

  // ── Connection lines ────────────────────────────────────────────────────────
  const linePositions = new Float32Array(MAX_SEGMENTS * 6);
  const lineGeo = new THREE.BufferGeometry();
  lineGeo.setAttribute("position", new THREE.BufferAttribute(linePositions, 3));
  lineGeo.setDrawRange(0, 0);

  const lineMat = new THREE.LineBasicMaterial({
    color: new THREE.Color("#4ca8e8"),
    transparent: true,
    opacity: 0,
    blending: THREE.AdditiveBlending,
  });
  const lines = new THREE.LineSegments(lineGeo, lineMat);
  scene.add(lines);

  // ── Electrons ──────────────────────────────────────────────────────────────
  const electronPositions = new Float32Array(MAX_ELECTRONS * 3);
  const electronGeo = new THREE.BufferGeometry();
  electronGeo.setAttribute("position", new THREE.BufferAttribute(electronPositions, 3));
  electronGeo.setDrawRange(0, 0);
  const electronMat = new THREE.PointsMaterial({
    color: 0xffffff, size: 0.8, transparent: true, opacity: 0.9,
    blending: THREE.AdditiveBlending, depthWrite: false,
  });
  const electronPoints = new THREE.Points(electronGeo, electronMat);
  scene.add(electronPoints);

  // ── State ──────────────────────────────────────────────────────────────────
  let state: OrbState = "idle";
  let analyser: AnalyserNode | null = null;
  let fftData: Uint8Array | null = null;

  // Lerped values
  let curRadius = 28;
  let curSpeed = 0.2;
  let curBrightness = 0.5;
  let curSize = 0.35;
  let curLines = 0.15;
  let curElectrons = 0;
  let cloudZ = 0;
  let cloudZVel = 0;

  let transitionEnergy = 0;
  let t = 0;

  const activeElectrons: Electron[] = [];
  let electronSpawnTimer = 0;

  const currentColor = new THREE.Color("#4ca8e8");

  // ── Helpers ────────────────────────────────────────────────────────────────
  function lerp(a: number, b: number, alpha: number) { return a + (b - a) * alpha; }

  function getAudio(): { bass: number; mid: number } {
    if (!analyser || !fftData) return { bass: 0, mid: 0 };
    analyser.getByteFrequencyData(fftData);
    let bassSum = 0;
    for (let i = 0; i < 8; i++) bassSum += fftData[i];
    const bass = bassSum / (8 * 255);
    let midSum = 0;
    for (let i = 8; i < 24; i++) midSum += fftData[i];
    const mid = midSum / (16 * 255);
    return { bass, mid };
  }

  // ── Animation loop ─────────────────────────────────────────────────────────
  let animId = 0;

  function animate() {
    animId = requestAnimationFrame(animate);
    t += 0.016;

    const target = STATE_TARGETS[state];
    const alpha = 0.02;
    curRadius     = lerp(curRadius, target.radius, alpha);
    curSpeed      = lerp(curSpeed, target.speed, alpha);
    curBrightness = lerp(curBrightness, target.brightness, alpha);
    curSize       = lerp(curSize, target.size, alpha);
    curLines      = lerp(curLines, target.lines, alpha);
    curElectrons  = lerp(curElectrons, target.electrons, alpha);

    // Color
    const targetColor = state === "thinking" ? COLOR_MAP.thinking
                      : state === "speaking"  ? COLOR_MAP.speaking
                      : COLOR_MAP.default;
    currentColor.lerp(targetColor, 0.015);
    particleMat.color.copy(currentColor);
    lineMat.color.copy(currentColor);

    // Transition tumble
    transitionEnergy *= 0.985;
    if (transitionEnergy > 0.01) {
      particles.rotation.x += transitionEnergy * 0.012 * Math.sin(t * 1.7);
      particles.rotation.y += transitionEnergy * 0.015;
      particles.rotation.z += transitionEnergy * 0.008 * Math.cos(t * 1.3);
    }

    // Depth Z breathing
    let targetZ: number;
    if (state === "thinking") {
      targetZ = Math.sin(t * 0.3) * 15 + Math.sin(t * 0.9) * 6;
    } else if (state === "speaking") {
      const { bass } = getAudio();
      targetZ = Math.sin(t * 0.15) * 6 - bass * 10;
    } else {
      targetZ = Math.sin(t * 0.12) * 8;
    }
    cloudZVel += (targetZ - cloudZ) * 0.008;
    cloudZVel *= 0.94;
    cloudZ += cloudZVel;

    const { bass, mid } = getAudio();

    // Particle physics
    const pos = particleGeo.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < N_PARTICLES; i++) {
      const ix = i * 3, iy = ix + 1, iz = ix + 2;
      const ph = phases[i];

      let vx = velocities[ix], vy = velocities[iy], vz = velocities[iz];
      const px = positions[ix], py = positions[iy], pz = positions[iz];

      // Noise motion
      vx += Math.sin(t * 0.05 + ph) * 0.001 * curSpeed;
      vy += Math.cos(t * 0.06 + ph * 1.3) * 0.001 * curSpeed;
      vz += Math.sin(t * 0.055 + ph * 0.7) * 0.001 * curSpeed;

      vx += Math.sin(t * 0.02 + ph * 2.1 + py * 0.1) * 0.0008 * curSpeed;
      vy += Math.cos(t * 0.025 + ph * 1.7 + pz * 0.1) * 0.0008 * curSpeed;
      vz += Math.sin(t * 0.022 + ph * 0.9 + px * 0.1) * 0.0008 * curSpeed;

      // Central attraction
      const dist = Math.sqrt(px * px + py * py + pz * pz) || 0.01;
      const pull = Math.max(0, dist - curRadius) * 0.002 + 0.0003;
      vx -= (px / dist) * pull;
      vy -= (py / dist) * pull;
      vz -= (pz / dist) * pull;

      // Bass push
      if (bass > 0.05) {
        vx += (px / dist) * bass * 0.02;
        vy += (py / dist) * bass * 0.02;
        vz += (pz / dist) * bass * 0.02;
      }

      // Mid (speaking)
      if (state === "speaking" && mid > 0.1) {
        const pulse = Math.sin(t * 8 + ph);
        vx += (px / dist) * mid * 0.012 * pulse;
        vy += (py / dist) * mid * 0.012 * pulse;
      }

      // Drag
      vx *= 0.992; vy *= 0.992; vz *= 0.992;

      velocities[ix] = vx; velocities[iy] = vy; velocities[iz] = vz;
      positions[ix] = px + vx;
      positions[iy] = py + vy;
      positions[iz] = pz + vz + (cloudZ - pz) * 0.0005;
    }
    pos.needsUpdate = true;

    // Connection lines
    const step = Math.max(1, Math.floor(N_PARTICLES / 600));
    const maxDist = 8 * (1 + bass * 0.5);
    const maxDistSq = maxDist * maxDist;
    let segCount = 0;

    for (let i = 0; i < N_PARTICLES && segCount < MAX_SEGMENTS - 1; i += step) {
      for (let j = i + step; j < N_PARTICLES && segCount < MAX_SEGMENTS - 1; j += step) {
        const dx = positions[i*3]   - positions[j*3];
        const dy = positions[i*3+1] - positions[j*3+1];
        const dz = positions[i*3+2] - positions[j*3+2];
        if (dx*dx + dy*dy + dz*dz < maxDistSq) {
          const base = segCount * 6;
          linePositions[base]   = positions[i*3];
          linePositions[base+1] = positions[i*3+1];
          linePositions[base+2] = positions[i*3+2];
          linePositions[base+3] = positions[j*3];
          linePositions[base+4] = positions[j*3+1];
          linePositions[base+5] = positions[j*3+2];
          segCount++;
        }
      }
    }

    (lineGeo.attributes.position as THREE.BufferAttribute).needsUpdate = true;
    lineGeo.setDrawRange(0, segCount * 2);
    lineMat.opacity = curLines * 0.12;

    // Electrons (thinking state)
    particleMat.size = curSize;
    particleMat.opacity = curBrightness;

    if (state === "thinking") {
      electronSpawnTimer += 0.016;
      if (electronSpawnTimer > 1.0 && activeElectrons.length < 3 && segCount > 0) {
        electronSpawnTimer = 0;
        const segIdx = Math.floor(Math.random() * segCount) * 6;
        activeElectrons.push({
          startPos: new THREE.Vector3(linePositions[segIdx], linePositions[segIdx+1], linePositions[segIdx+2]),
          endPos:   new THREE.Vector3(linePositions[segIdx+3], linePositions[segIdx+4], linePositions[segIdx+5]),
          t: 0,
          speed: 0.003 + Math.random() * 0.003,
        });
      }
    }

    for (let i = activeElectrons.length - 1; i >= 0; i--) {
      const el = activeElectrons[i];
      el.t += el.speed;
      if (el.t >= 1) { activeElectrons.splice(i, 1); continue; }
      const base = i * 3;
      electronPositions[base]   = el.startPos.x + (el.endPos.x - el.startPos.x) * el.t;
      electronPositions[base+1] = el.startPos.y + (el.endPos.y - el.startPos.y) * el.t;
      electronPositions[base+2] = el.startPos.z + (el.endPos.z - el.startPos.z) * el.t;
    }
    (electronGeo.attributes.position as THREE.BufferAttribute).needsUpdate = true;
    electronGeo.setDrawRange(0, activeElectrons.length);

    // Camera orbit
    camera.position.x = Math.sin(t * 0.02) * 5;
    camera.position.y = Math.cos(t * 0.03) * 3;
    camera.lookAt(0, 0, cloudZ * 0.2);

    renderer.render(scene, camera);
  }

  animate();

  // Resize
  function onResize() {
    renderer.setSize(window.innerWidth, window.innerHeight);
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
  }
  window.addEventListener("resize", onResize);

  return {
    setState(newState: OrbState) {
      if (newState !== state) {
        transitionEnergy = 1.0;
        state = newState;
      }
    },
    setAnalyser(a: AnalyserNode) {
      analyser = a;
      fftData = new Uint8Array(a.frequencyBinCount);
    },
    dispose() {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", onResize);
      renderer.dispose();
    },
  };
}
