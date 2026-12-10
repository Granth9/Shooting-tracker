// Golf-style drawing on the video: straight lines and a three-point angle tool. Drawings are fixed to
// the image (not to a moment), so they stay put while the clip plays. They are not saved.

import { imageRect } from "./pose-overlay.js?v=3";

const COLOR = "#ffe14d";
const DEG = 180 / Math.PI;

export function createDrawing({ canvas, video, onChange = () => {} }) {
  const shapes = [];
  let tool = null;
  let pending = [];
  let hover = null;

  const toImage = (event) => {
    const box = canvas.getBoundingClientRect();
    const rect = imageRect(canvas, video);
    const x = (event.clientX - box.left - rect.left) / rect.width;
    const y = (event.clientY - box.top - rect.top) / rect.height;
    return x >= 0 && x <= 1 && y >= 0 && y <= 1 ? { x, y } : null;
  };

  function setTool(next) {
    tool = tool === next ? null : next;
    pending = [];
    hover = null;
    canvas.classList.toggle("vr-drawing", Boolean(tool));
    draw();
    onChange(tool);
  }

  function clear() {
    shapes.length = 0;
    pending = [];
    draw();
    onChange(tool);
  }

  function draw() {
    const context = canvas.getContext("2d");
    const { width, height } = canvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    const rect = imageRect(canvas, video);
    if (!rect.width) return;
    // Angles are measured in pixels of the displayed image, so they match what you see.
    const screen = (point) => ({ x: rect.left + point.x * rect.width, y: rect.top + point.y * rect.height });
    const all = [...shapes];
    if (tool && pending.length) all.push({ kind: tool, points: [...pending, ...(hover ? [hover] : [])], draft: true });
    for (const shape of all) {
      const points = shape.points.map(screen);
      context.strokeStyle = COLOR;
      context.fillStyle = COLOR;
      context.lineWidth = 2.5;
      context.setLineDash(shape.draft ? [6, 4] : []);
      context.shadowColor = "#000a";
      context.shadowBlur = 3;
      context.beginPath();
      points.forEach((point, index) => (index ? context.lineTo(point.x, point.y) : context.moveTo(point.x, point.y)));
      context.stroke();
      context.setLineDash([]);
      for (const point of points) {
        context.beginPath();
        context.arc(point.x, point.y, 4, 0, Math.PI * 2);
        context.fill();
      }
      context.shadowBlur = 0;
      let label = "";
      let at = null;
      if (shape.kind === "line" && points.length === 2) {
        const [a, b] = points;
        // Angle from vertical, the way golf apps label a spine or shaft line.
        const fromVertical = Math.abs(Math.atan2(b.x - a.x, -(b.y - a.y)) * DEG);
        label = `${Math.round(Math.min(fromVertical, 180 - fromVertical))}° from vertical`;
        at = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      }
      if (shape.kind === "angle" && points.length === 3) {
        const [a, vertex, c] = points;
        const first = Math.atan2(a.y - vertex.y, a.x - vertex.x);
        const second = Math.atan2(c.y - vertex.y, c.x - vertex.x);
        let sweep = Math.abs(second - first);
        if (sweep > Math.PI) sweep = Math.PI * 2 - sweep;
        label = `${Math.round(sweep * DEG)}°`;
        at = vertex;
        context.beginPath();
        const start = first;
        const clockwise = ((second - first + Math.PI * 3) % (Math.PI * 2)) - Math.PI < 0;
        context.arc(vertex.x, vertex.y, 26, start, start + (clockwise ? -sweep : sweep), clockwise);
        context.stroke();
      }
      if (label && at) {
        context.font = "700 12px system-ui, sans-serif";
        const width_ = context.measureText(label).width + 12;
        context.fillStyle = "#1d1a05e0";
        context.beginPath();
        context.roundRect(at.x + 10, at.y - 22, width_, 20, 5);
        context.fill();
        context.fillStyle = COLOR;
        context.fillText(label, at.x + 16, at.y - 8);
      }
    }
  }

  canvas.addEventListener("pointerdown", (event) => {
    if (!tool) return;
    const point = toImage(event);
    if (!point) return;
    event.preventDefault();
    pending.push(point);
    const needed = tool === "line" ? 2 : 3;
    if (pending.length === needed) {
      shapes.push({ kind: tool, points: pending });
      pending = [];
      hover = null;
    }
    draw();
    onChange(tool);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!tool || !pending.length) return;
    hover = toImage(event);
    draw();
  });

  return {
    setTool, clear, draw,
    get tool() { return tool; },
    get count() { return shapes.length; },
    hint() {
      if (tool === "line") return pending.length ? "Click the end of the line." : "Click the start of the line.";
      if (tool === "angle") return ["Click the first end of the angle.", "Click the corner of the angle.", "Click the other end."][pending.length];
      return "";
    },
  };
}

/** A PNG of the current frame at the video's own resolution, with the visible overlays on top. */
export function captureStill(video, layers) {
  const width = video.videoWidth;
  const height = video.videoHeight;
  if (!width || !height) return Promise.resolve(null);
  const out = document.createElement("canvas");
  out.width = width;
  out.height = height;
  const context = out.getContext("2d");
  context.drawImage(video, 0, 0, width, height);
  for (const layer of layers) {
    if (!layer || layer.hidden || !layer.width) continue;
    const rect = imageRect(layer, video);
    const scale = layer.width / layer.getBoundingClientRect().width;
    context.drawImage(layer, rect.left * scale, rect.top * scale, rect.width * scale, rect.height * scale, 0, 0, width, height);
  }
  return new Promise((resolve) => out.toBlob(resolve, "image/png"));
}
