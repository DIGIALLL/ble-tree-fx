// Живой 3D-вид ёлки. Тянуть пальцем или мышью: вращать.
class TreeFxCard extends HTMLElement {
  setConfig(config) {
    this.config = config;
    if (this.canvas) return;
    this.innerHTML = `<ha-card style="background:#05070d;overflow:hidden;position:relative">
      <canvas style="width:100%;display:block;touch-action:pan-y;cursor:grab"></canvas>
      <div style="position:absolute;left:12px;top:10px;font-size:12px;color:#9aa4b8"></div></ha-card>`;
    this.canvas = this.querySelector("canvas");
    this.note = this.querySelector("div");
    this.angle = 0;
    this.spin = config.rotate !== false;
    let from = null;
    this.canvas.addEventListener("pointerdown", (e) => { from = [e.clientX, this.angle]; this.spin = false; this.canvas.setPointerCapture(e.pointerId); });
    this.canvas.addEventListener("pointermove", (e) => { if (from) { this.angle = from[1] + (e.clientX - from[0]) / 90; this.draw(); } });
    for (const n of ["pointerup", "pointercancel"]) this.canvas.addEventListener(n, () => (from = null));
    this.canvas.addEventListener("dblclick", () => { this.angle = 0; this.spin = config.rotate !== false; });
  }
  set hass(hass) {
    this._hass = hass;
    if (this.isConnected) this.start();
  }
  connectedCallback() { if (this._hass) this.start(); }
  disconnectedCallback() {
    const u = this.unsub; this.unsub = null; this.starting = false;
    if (u) u.then((f) => f()).catch(() => {});
  }
  start() {
    if (this.unsub) return;
    this.unsub = this._hass.connection.subscribeMessage((m) => this.onFrame(m), { type: "tree_fx/view" });
    this.unsub.catch((e) => { this.note.textContent = "Нет данных: " + (e.message || e.code); });
  }
  onFrame(m) {
    if (m.map) { this.map = m.map; return; }
    this.cols = m.c;
    this.note.textContent = m.live ? "● в эфире" : "имитация";
    this.note.style.color = m.live ? "#5fd38a" : "#9aa4b8";
    if (this.spin) this.angle += 0.02;
    this.draw();
  }
  draw() {
    if (!this.map || !this.cols) return;
    const cv = this.canvas, w = cv.clientWidth, h = this.config.height || 420;
    if (!w) return;
    const r = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(w * r) || cv.height !== Math.round(h * r)) {
      cv.width = Math.round(w * r); cv.height = Math.round(h * r); cv.style.height = h + "px";
    }
    const g = cv.getContext("2d"), k = Math.min(h * 0.88, w * 1.5), s = Math.sin(this.angle), c = Math.cos(this.angle);
    g.setTransform(r, 0, 0, r, 0, 0);
    g.globalCompositeOperation = "source-over";
    g.fillStyle = "#05070d"; g.fillRect(0, 0, w, h);
    const pts = this.map.map((p, i) => [p[0] * c + p[2] * s, p[1], p[2] * c - p[0] * s, i]).sort((a, b) => a[2] - b[2]);
    g.globalCompositeOperation = "lighter";
    for (const [x, y, z, i] of pts) {
      const n = parseInt(this.cols.substr(i * 6, 6), 16);
      const px = w / 2 + x * k, py = h * 0.95 - y * k, near = z > -0.03 ? 1 : 0.35;
      const lit = Math.max(n >> 16, (n >> 8) & 255, n & 255) / 255;
      if (lit < 0.02) { g.fillStyle = "rgba(70,80,100,.35)"; g.fillRect(px - 1, py - 1, 2, 2); continue; }
      const rgb = `${n >> 16},${(n >> 8) & 255},${n & 255}`, rad = k * 0.03;
      const gr = g.createRadialGradient(px, py, 0, px, py, rad);
      gr.addColorStop(0, `rgba(${rgb},${near})`); gr.addColorStop(0.25, `rgba(${rgb},${0.55 * near})`); gr.addColorStop(1, `rgba(${rgb},0)`);
      g.fillStyle = gr; g.fillRect(px - rad, py - rad, rad * 2, rad * 2);
    }
  }
  getCardSize() { return 8; }
  getGridOptions() { return { columns: 12, rows: "auto" }; }
  static getStubConfig() { return {}; }
}
if (!customElements.get("tree-fx-card")) {
  customElements.define("tree-fx-card", TreeFxCard);
  window.customCards = window.customCards || [];
  window.customCards.push({ type: "tree-fx-card", name: "Ёлка 3D", description: "Живой вид ёлки: что сейчас на гирлянде" });
}
