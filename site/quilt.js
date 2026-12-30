/* The quilt. Every patch is one way to split the things, woven like checked cotton:
   the first things run down, the rest run across, each in the colour of whoever gets it.
   Patches fade to a pale weave once the answers rule them out. */

const COLOURS = ["#3549B6", "#C4372F", "#F2AE2A"];
const FADED = ["#BECAE8", "#CAD5EE", "#D3DDF2"];
const calm = matchMedia("(prefers-reduced-motion: reduce)");

class Quilt {
  constructor(canvas) {
    this.canvas = canvas;
    this.people = this.things = 0;
    this.level = this.goal = null;   // how strong each patch's colour is, from 0 to 1: now, and soon
    this.place = null;               // the patch that was picked
    new ResizeObserver(() => this.weave()).observe(canvas);
  }

  /* patches: a digit for every split, 0 for ruled out and 9 for certain. Empty means anything is possible.
     place: the one that was picked, if there is one. The others step back. */
  show(people, things, patches, place = null) {
    const size = people ** things;
    const goal = new Float32Array(size).fill(1);
    if (patches) for (let i = 0; i < size; i++) goal[i] = +patches[i] && 0.4 + 0.6 * Math.sqrt(patches[i] / 9);
    if (place !== null) for (let i = 0; i < size; i++) goal[i] *= i === place ? 1 : 0.3;
    this.place = place;
    if (people !== this.people || things !== this.things) {
      [this.people, this.things, this.level] = [people, things, new Float32Array(size)];
      this.weave();
    }
    this.goal = goal;
    this.fade();
  }

  /* Where a patch is, in pixels. */
  spot(i) {
    const across = this.people ** (this.things >> 1);
    const [w, h] = [this.canvas.width / (this.people ** this.things / across), this.canvas.height / across];
    return [Math.floor(i / across) * w, (i % across) * h, w, h];
  }

  /* Draw every patch twice, off screen: once in colour and once faded. */
  weave() {
    const box = this.canvas.getBoundingClientRect(), sharp = Math.min(devicePixelRatio || 1, 2);
    if (!box.width || !this.things) return;
    this.canvas.width = this.canvas.height = Math.round(box.width * sharp);
    this.coloured = this.cloth(COLOURS, sharp);
    this.faded = this.cloth(FADED, sharp);
    this.draw();
  }

  cloth(colours, sharp) {
    const cloth = document.createElement("canvas");
    cloth.width = cloth.height = this.canvas.width;
    const pen = cloth.getContext("2d"), down = Math.ceil(this.things / 2), owners = [];
    for (let i = 0; i < this.level.length; i++) {
      for (let k = this.things - 1, rest = i; k >= 0; k--, rest = Math.floor(rest / this.people)) owners[k] = rest % this.people;
      let [x, y, w, h] = this.spot(i);
      const seam = Math.min(w, h) > 7 * sharp ? sharp : 0;
      [w, h] = [w - seam, h - seam];
      owners.slice(0, down).forEach((who, k) => {
        pen.fillStyle = colours[who];
        pen.fillRect(x + (w * k) / down, y, w / down + 0.4, h);
      });
      pen.globalAlpha = 0.72;
      owners.slice(down).forEach((who, k, across) => {
        const band = h / across.length;
        pen.fillStyle = colours[who];
        pen.fillRect(x, y + band * (k + 0.21), w, band * 0.58);
      });
      pen.globalAlpha = 1;
    }
    return cloth;
  }

  draw() {
    const pen = this.canvas.getContext("2d");
    if (!this.coloured) return;
    pen.clearRect(0, 0, this.canvas.width, this.canvas.height);
    pen.globalAlpha = 1;
    pen.drawImage(this.faded, 0, 0);
    this.level.forEach((strength, i) => {
      if (strength < 0.01) return;
      const [x, y, w, h] = this.spot(i);
      pen.globalAlpha = Math.min(1, strength);
      pen.drawImage(this.coloured, x, y, w, h, x, y, w, h);
    });
    if (this.place === null) return;
    const [x, y, w, h] = this.spot(this.place), edge = this.canvas.width / 160;
    pen.globalAlpha = 1;
    pen.strokeStyle = "#1B2460";
    pen.lineWidth = edge;
    pen.strokeRect(x - edge / 2, y - edge / 2, w + edge, h + edge);
  }

  /* The middle of the picked patch, from 0 to 1 across and down. */
  middle() {
    const [x, y, w, h] = this.spot(this.place);
    return [(x + w / 2) / this.canvas.width, (y + h / 2) / this.canvas.height];
  }

  /* Patches change one by one, not all at once, like threads being pulled. */
  fade() {
    cancelAnimationFrame(this.frame);
    if (calm.matches) {
      this.level = this.goal.slice();
      return this.draw();
    }
    const from = this.level.slice(), start = performance.now(), spread = 600, each = 350;
    const delay = from.map((_, i) => spread * ((i * 0.618034) % 1));
    const step = (now) => {
      const passed = now - start;
      this.goal.forEach((goal, i) => {
        const part = Math.min(1, Math.max(0, (passed - delay[i]) / each));
        this.level[i] = from[i] + (goal - from[i]) * part;
      });
      this.draw();
      if (passed < spread + each) this.frame = requestAnimationFrame(step);
    };
    this.frame = requestAnimationFrame(step);
  }
}
