/**
 * BEN AI Visual Core & Ambient Deep-Space Particle Renderer
 * Lightweight Canvas 2D implementation supporting 6 distinct operational states:
 * Idle, Thinking, Listening, Generating, Error, Offline.
 */

export class BenVisualEngine {
  constructor(spaceCanvasId, orbCanvasId) {
    this.spaceCanvas = document.getElementById(spaceCanvasId);
    this.orbCanvas = document.getElementById(orbCanvasId);
    this.sCtx = this.spaceCanvas ? this.spaceCanvas.getContext('2d') : null;
    this.oCtx = this.orbCanvas ? this.orbCanvas.getContext('2d') : null;

    this.state = 'Idle';
    this.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.particlesEnabled = true;
    this.orbTheme = 'cyber'; // 'cyber' (blue/cyan/mint) | 'mint'
    this.rafId = null;
    this.orbVisible = true;
    this.lastFrame = 0;

    this.stars = Array.from({ length: 70 }, () => ({
      x: Math.random(),
      y: Math.random(),
      r: Math.random() * 1.4 + 0.35,
      phase: Math.random() * Math.PI * 2,
      speed: Math.random() * 0.6 + 0.25,
      vx: (Math.random() - 0.5) * 0.004,
      vy: (Math.random() - 0.5) * 0.004,
    }));

    this.orbParticles = Array.from({ length: 34 }, (_, i) => ({
      angle: (i / 34) * Math.PI * 2,
      radius: 44 + Math.random() * 34,
      size: Math.random() * 1.8 + 0.8,
      speed: (Math.random() * 0.5 + 0.3) * (i % 2 === 0 ? 1 : -1),
      tilt: (Math.random() - 0.5) * 0.9,
    }));

    this._onResize = this._resizeSpace.bind(this);
    window.addEventListener('resize', this._onResize);
    this._resizeSpace();
    this._setupOrbResolution();
  }

  _resizeSpace() {
    if (!this.spaceCanvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.spaceW = window.innerWidth;
    this.spaceH = window.innerHeight;
    this.spaceCanvas.width = Math.floor(this.spaceW * dpr);
    this.spaceCanvas.height = Math.floor(this.spaceH * dpr);
    if (this.sCtx) this.sCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (this.orbVisible) this._setupOrbResolution();
  }

  _setupOrbResolution() {
    if (!this.orbCanvas) return;
    const rect = this.orbCanvas.getBoundingClientRect();
    const cssSize = rect.width || 196;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.orbSize = cssSize;
    this.orbCanvas.width = Math.floor(cssSize * dpr);
    this.orbCanvas.height = Math.floor(cssSize * dpr);
    if (this.oCtx) this.oCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  setState(nextState) {
    const valid = ['Idle', 'Thinking', 'Listening', 'Generating', 'Error', 'Offline'];
    this.state = valid.includes(nextState) ? nextState : 'Idle';
    const labelEl = document.getElementById('orb-state-tag');
    if (labelEl) labelEl.textContent = this.state.toUpperCase();
  }

  setParticlesEnabled(enabled) {
    this.particlesEnabled = Boolean(enabled);
    if (!this.particlesEnabled && this.sCtx) {
      this.sCtx.clearRect(0, 0, this.spaceW, this.spaceH);
    }
  }

  setOrbTheme(theme) {
    this.orbTheme = theme === 'mint' ? 'mint' : 'cyber';
  }

  setOrbVisible(visible) {
    this.orbVisible = Boolean(visible);
    if (visible) this._setupOrbResolution();
  }

  _getPalette() {
    const isMint = this.orbTheme === 'mint';
    switch (this.state) {
      case 'Thinking':
        return { p: '#3a6cff', s: '#c1faff', a: '#5df0a8', glow: 'rgba(58, 108, 255, 0.55)', speed: 2.2 };
      case 'Listening':
        return { p: '#06b6d4', s: '#c1faff', a: '#5df0a8', glow: 'rgba(143, 232, 255, 0.6)', speed: 2.0 };
      case 'Generating':
        return { p: '#5df0a8', s: '#c1faff', a: '#3a6cff', glow: 'rgba(93, 240, 168, 0.55)', speed: 2.8 };
      case 'Error':
        return { p: '#f87171', s: '#fca5a5', a: '#fbbf24', glow: 'rgba(248, 113, 113, 0.5)', speed: 1.5 };
      case 'Offline':
        return { p: '#475569', s: '#64748b', a: '#94a3b8', glow: 'rgba(100, 116, 139, 0.25)', speed: 0.35 };
      case 'Idle':
      default:
        return isMint
          ? { p: '#2fd38a', s: '#5df0a8', a: '#c1faff', glow: 'rgba(93, 240, 168, 0.45)', speed: 0.9 }
          : { p: '#3a6cff', s: '#8fe8ff', a: '#5df0a8', glow: 'rgba(58, 108, 255, 0.48)', speed: 0.95 };
    }
  }

  start() {
    if (this.rafId) return;
    if (this.reducedMotion) {
      this._drawSpace(0, 0);
      this._drawOrb(0, 0);
      return;
    }
    const tick = (nowMs) => {
      this.rafId = requestAnimationFrame(tick);
      if (document.hidden) return;
      const dt = this.lastFrame ? Math.min((nowMs - this.lastFrame) * 0.001, 0.05) : 0.016;
      this.lastFrame = nowMs;
      const t = nowMs * 0.001;

      if (this.particlesEnabled) this._drawSpace(t, dt);
      if (this.orbVisible) this._drawOrb(t, dt);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  _drawSpace(t, dt) {
    if (!this.sCtx) return;
    const ctx = this.sCtx;
    ctx.clearRect(0, 0, this.spaceW, this.spaceH);
    for (const st of this.stars) {
      st.x = (st.x + st.vx * dt + 1) % 1;
      st.y = (st.y + st.vy * dt + 1) % 1;
      const alpha = 0.22 + 0.5 * (0.5 + 0.5 * Math.sin(t * st.speed + st.phase));
      ctx.fillStyle = `rgba(207, 224, 255, ${alpha.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(st.x * this.spaceW, st.y * this.spaceH, st.r, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  _drawOrb(t, dt) {
    if (!this.oCtx) return;
    const ctx = this.oCtx;
    const size = this.orbSize || 196;
    const cx = size / 2;
    const cy = size / 2;
    const scale = size / 196;
    const pal = this._getPalette();

    ctx.clearRect(0, 0, size, size);
    ctx.save();
    ctx.scale(scale, scale);

    // 1. Atmospheric outer aura
    const breath = 1 + Math.sin(t * 1.8 * pal.speed) * (this.state === 'Listening' ? 0.09 : 0.045);
    const aura = ctx.createRadialGradient(98, 98, 12, 98, 98, 90 * breath);
    aura.addColorStop(0, pal.glow);
    aura.addColorStop(0.55, 'rgba(58, 108, 255, 0.12)');
    aura.addColorStop(1, 'transparent');
    ctx.fillStyle = aura;
    ctx.beginPath();
    ctx.arc(98, 98, 92, 0, Math.PI * 2);
    ctx.fill();

    // 2. Orbital precision rings
    ctx.save();
    ctx.translate(98, 98);
    ctx.rotate(t * 0.45 * pal.speed);
    ctx.strokeStyle = 'rgba(193, 250, 255, 0.28)';
    ctx.lineWidth = 1.25;
    for (let s = 0; s < 3; s++) {
      ctx.beginPath();
      ctx.arc(0, 0, 68, s * ((Math.PI * 2) / 3) + 0.2, (s + 1) * ((Math.PI * 2) / 3) - 0.25);
      ctx.stroke();
    }
    ctx.restore();

    ctx.save();
    ctx.translate(98, 98);
    ctx.rotate(-t * 0.65 * pal.speed);
    ctx.strokeStyle = pal.a;
    ctx.globalAlpha = this.state === 'Offline' ? 0.25 : 0.55;
    ctx.lineWidth = 1.6;
    for (let s = 0; s < 4; s++) {
      ctx.beginPath();
      ctx.arc(0, 0, 52, s * (Math.PI / 2) + 0.3, (s + 1) * (Math.PI / 2) - 0.35);
      ctx.stroke();
    }
    ctx.restore();

    // 3. Soft orbiting motes around the core
    for (const p of this.orbParticles) {
      p.angle += dt * p.speed * pal.speed;
      const px = 98 + Math.cos(p.angle) * p.radius;
      const py = 98 + Math.sin(p.angle) * (p.radius * (0.68 + Math.sin(t + p.tilt) * 0.16));
      ctx.fillStyle = pal.s;
      ctx.globalAlpha = this.state === 'Offline' ? 0.22 : 0.65;
      ctx.beginPath();
      ctx.arc(px, py, p.size, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;

    // 4. Volumetric core sphere
    const coreR = 32 * breath;
    const sphereGrad = ctx.createRadialGradient(88, 86, 4, 98, 98, coreR + 8);
    sphereGrad.addColorStop(0, '#ffffff');
    sphereGrad.addColorStop(0.28, pal.s);
    sphereGrad.addColorStop(0.7, pal.p);
    sphereGrad.addColorStop(1, 'rgba(4, 6, 15, 0.2)');
    ctx.fillStyle = sphereGrad;
    ctx.beginPath();
    ctx.arc(98, 98, coreR, 0, Math.PI * 2);
    ctx.fill();

    // 5. Inner horizon rim
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.6)';
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(98, 98, coreR * 0.72, 0, Math.PI * 2);
    ctx.stroke();

    ctx.restore();
  }
}
