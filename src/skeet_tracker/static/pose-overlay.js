// Draw tracked landmarks and a projected reference trace onto the displayed video image.

import { SEGMENTS, TRACKED } from "./pose-data.js?v=2";

export const COLORS = {
  observed: "#7cf29a",
  observedEdge: "#0c241b",
  uncertain: "#f2c46d",
  reference: "#ff9b54",
  highlight: "#5fd3ff",
};

/** The rectangle the video image occupies inside its element (object-fit: contain). */
export function imageRect(element, video) {
  const { width, height } = element.getBoundingClientRect();
  const aspect = video.videoWidth && video.videoHeight ? video.videoWidth / video.videoHeight : width / height;
  const viewWidth = Math.min(width, height * aspect);
  const viewHeight = Math.min(height, width / aspect);
  return { left: (width - viewWidth) / 2, top: (height - viewHeight) / 2, width: viewWidth, height: viewHeight, outerWidth: width, outerHeight: height };
}

/** Convert a click on the overlay to normalized image coordinates, or null outside the image. */
export function eventToImage(event, canvas, video) {
  const box = canvas.getBoundingClientRect();
  const rect = imageRect(canvas, video);
  const x = (event.clientX - box.left - rect.left) / rect.width;
  const y = (event.clientY - box.top - rect.top) / rect.height;
  return x >= 0 && x <= 1 && y >= 0 && y <= 1 ? { x, y } : null;
}

function prepare(canvas) {
  const context = canvas.getContext("2d");
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);
  return context;
}

/**
 * mine: image pose ({x, y, ok} in image-height units, x scaled by aspect) or null.
 * reference: projected points in the same units, or null. highlight: joint indexes to emphasize.
 */
export function drawOverlay(canvas, video, { mine, reference, aspect, highlight = [], opacity = 1, show = {}, legend = [], angles = [] }) {
  const context = prepare(canvas);
  const rect = imageRect(canvas, video);
  if (!rect.width) return;
  const toScreen = (point) => [rect.left + (point.x / aspect) * rect.width, rect.top + point.y * rect.height];
  context.save();
  context.beginPath();
  context.rect(rect.left, rect.top, rect.width, rect.height);
  context.clip();
  context.lineCap = "round";
  context.lineJoin = "round";
  const lit = new Set(highlight);

  if (mine && show.observed !== false) {
    context.globalAlpha = 1;
    for (const [a, b] of SEGMENTS) {
      // A segment is drawn only when both of its landmarks are seen.
      if (!mine[a]?.ok || !mine[b]?.ok) continue;
      const [x1, y1] = toScreen(mine[a]);
      const [x2, y2] = toScreen(mine[b]);
      const on = lit.has(a) && lit.has(b);
      context.strokeStyle = COLORS.observedEdge;
      context.lineWidth = on ? 7 : 5;
      context.beginPath();
      context.moveTo(x1, y1);
      context.lineTo(x2, y2);
      context.stroke();
      context.strokeStyle = on ? COLORS.highlight : COLORS.observed;
      context.lineWidth = on ? 4 : 2.6;
      context.stroke();
    }
    for (const joint of TRACKED) {
      const point = mine[joint];
      if (!point) continue;
      const [x, y] = toScreen(point);
      const on = lit.has(joint);
      if (point.ok) {
        context.fillStyle = COLORS.observedEdge;
        context.beginPath();
        context.arc(x, y, on ? 6.5 : 4.5, 0, Math.PI * 2);
        context.fill();
        context.fillStyle = on ? COLORS.highlight : COLORS.observed;
        context.beginPath();
        context.arc(x, y, on ? 5 : 3, 0, Math.PI * 2);
        context.fill();
      } else if (on) {
        // A needed landmark that is hidden: mark where the model guessed it, hollow and amber.
        context.strokeStyle = COLORS.uncertain;
        context.setLineDash([2, 3]);
        context.lineWidth = 1.5;
        context.beginPath();
        context.arc(x, y, 7, 0, Math.PI * 2);
        context.stroke();
        context.setLineDash([]);
      }
    }
  }
  if (reference && show.reference !== false) {
    context.globalAlpha = opacity;
    context.setLineDash([7, 5]);
    for (const [a, b] of SEGMENTS) {
      const [x1, y1] = toScreen(reference[a]);
      const [x2, y2] = toScreen(reference[b]);
      context.strokeStyle = COLORS.reference;
      context.lineWidth = lit.has(a) && lit.has(b) ? 3 : 1.8;
      context.beginPath();
      context.moveTo(x1, y1);
      context.lineTo(x2, y2);
      context.stroke();
    }
    context.setLineDash([]);
    for (const joint of TRACKED) {
      const [x, y] = toScreen(reference[joint]);
      context.strokeStyle = COLORS.reference;
      context.lineWidth = 1.6;
      context.beginPath();
      context.arc(x, y, lit.has(joint) ? 5 : 3, 0, Math.PI * 2);
      context.stroke();
    }
  }

  if (angles.length) drawAngles(context, angles, toScreen, rect);
  context.restore();

  // Legend inside the image, bottom-left.
  if (legend.length) {
    context.font = "600 11px system-ui, sans-serif";
    const lineHeight = 16;
    // Shorten labels that would run past the image (a portrait clip leaves little room).
    const room = rect.width - 16 - 34;
    const fit = (text) => {
      if (context.measureText(text).width <= room) return text;
      let cut = text;
      while (cut.length > 4 && context.measureText(`${cut}…`).width > room) cut = cut.slice(0, -1);
      return `${cut}…`;
    };
    legend = legend.map((item) => ({ ...item, label: fit(item.label) }));
    const widths = legend.map((item) => context.measureText(item.label).width);
    const boxWidth = Math.max(...widths) + 34;
    const x0 = rect.left + 8;
    const y0 = rect.top + rect.height - 8 - legend.length * lineHeight - 6;
    context.fillStyle = "#101d19d0";
    context.beginPath();
    context.roundRect(x0, y0, boxWidth, legend.length * lineHeight + 8, 5);
    context.fill();
    legend.forEach((item, index) => {
      const y = y0 + 4 + index * lineHeight + lineHeight / 2;
      context.strokeStyle = item.color;
      context.lineWidth = 2.5;
      context.setLineDash(item.dashed ? [5, 3] : []);
      context.beginPath();
      context.moveTo(x0 + 7, y);
      context.lineTo(x0 + 24, y);
      context.stroke();
      context.setLineDash([]);
      context.fillStyle = "#eef5ee";
      context.fillText(item.label, x0 + 29, y + 4);
    });
  }
}

const TONES = {
  good: { fill: "#0f3d2ad9", edge: "#7cf29a", text: "#eafff0" },
  off: { fill: "#4a2410d9", edge: "#ffb36b", text: "#fff1e6" },
  plain: { fill: "#101d19d0", edge: "#c9d6cf", text: "#eef5ee" },
};

/** Angle chips (golf-style): a label at a joint, and for the spine a vertical guide with an arc. */
function drawAngles(context, angles, toScreen, rect) {
  context.globalAlpha = 1;
  const placed = [];
  for (const item of angles) {
    const [ax, ay] = toScreen(item.anchor);
    const tone = TONES[item.tone] || TONES.plain;
    if (item.line) {
      // A straight measured span (heel to heel) with end ticks.
      const [x1, y1] = toScreen(item.line.from);
      const [x2, y2] = toScreen(item.line.to);
      context.strokeStyle = tone.edge;
      context.lineWidth = 2.5;
      context.beginPath();
      context.moveTo(x1, y1);
      context.lineTo(x2, y2);
      for (const [x, y] of [[x1, y1], [x2, y2]]) {
        context.moveTo(x, y - 7);
        context.lineTo(x, y + 7);
      }
      context.stroke();
    }
    if (item.guide) {
      const [hx, hy] = toScreen(item.guide.from);
      const [sx, sy] = toScreen(item.guide.to);
      const length = Math.hypot(sx - hx, sy - hy);
      context.setLineDash([4, 4]);
      context.strokeStyle = "#ffffffb0";
      context.lineWidth = 1.5;
      context.beginPath();
      context.moveTo(hx, hy);
      context.lineTo(hx, hy - length);
      context.stroke();
      context.setLineDash([]);
      context.strokeStyle = tone.edge;
      context.lineWidth = 2.5;
      context.beginPath();
      context.moveTo(hx, hy);
      context.lineTo(sx, sy);
      context.stroke();
      const up = -Math.PI / 2;
      const lean = Math.atan2(sy - hy, sx - hx);
      context.beginPath();
      context.arc(hx, hy, Math.min(34, length * 0.45), Math.min(up, lean), Math.max(up, lean));
      context.stroke();
    }
    context.font = `${item.focus ? 700 : 600} 12px system-ui, sans-serif`;
    const width = context.measureText(item.text).width + 14;
    const height = 20;
    // Put the chip beside the joint, nudged down if it would cover an earlier chip.
    let x = Math.min(ax + 12, rect.left + rect.width - width - 4);
    let y = ay - height / 2;
    for (let tries = 0; tries < 6 && placed.some((box) => Math.abs(box.y - y) < height + 2 && x < box.x + box.w && box.x < x + width); tries += 1) {
      y += height + 3;
    }
    y = Math.max(rect.top + 4, Math.min(y, rect.top + rect.height - height - 4));
    placed.push({ x, y, w: width });
    context.fillStyle = tone.fill;
    context.strokeStyle = item.focus ? COLORS.highlight : tone.edge;
    context.lineWidth = item.focus ? 2 : 1.2;
    context.beginPath();
    context.roundRect(x, y, width, height, 5);
    context.fill();
    context.stroke();
    context.fillStyle = tone.text;
    context.fillText(item.text, x + 7, y + 14);
  }
}

/** Sparkline of a series over clip time with gaps, an optional second series, and a playhead. */
export function drawSeries(canvas, { mine, reference, duration, time, range }) {
  const context = prepare(canvas);
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !duration) return;
  const values = [...mine, ...(reference || [])].map((point) => point.value).filter((value) => value != null);
  let [low, high] = range || [Math.min(0, ...values), Math.max(0, ...values)];
  if (high - low < 1e-6) {
    low -= 1;
    high += 1;
  }
  const pad = 3;
  const x = (t) => (t / duration) * width;
  const y = (value) => pad + (1 - (value - low) / (high - low)) * (height - pad * 2);
  context.strokeStyle = "#9aa9a133";
  context.lineWidth = 1;
  context.beginPath();
  context.moveTo(0, y(0));
  context.lineTo(width, y(0));
  context.stroke();
  const line = (series, color, dashed) => {
    context.strokeStyle = color;
    context.lineWidth = 1.6;
    context.setLineDash(dashed ? [4, 3] : []);
    context.beginPath();
    let drawing = false;
    let last = -Infinity;
    for (const point of series) {
      // A missing sample or a long jump in time leaves a visible gap.
      if (point.value == null || point.t - last > 0.25) drawing = false;
      if (point.value == null) continue;
      if (!drawing) context.moveTo(x(point.t), y(point.value));
      else context.lineTo(x(point.t), y(point.value));
      drawing = true;
      last = point.t;
    }
    context.stroke();
    context.setLineDash([]);
  };
  if (reference) line(reference, COLORS.reference, true);
  line(mine, "#2f7a52", false);
  context.strokeStyle = "#c2410c";
  context.lineWidth = 1.5;
  context.beginPath();
  context.moveTo(x(time), 0);
  context.lineTo(x(time), height);
  context.stroke();
}

/** Same colors as the 3D figure's lines, so a line means the same thing everywhere. */
export const POSTURE = { spine: "#ffd34d", shoulders: "#5fd4ff", hips: "#5fd4ff", knee: "#c792ff", feet: "#ffd34d", head: "#ffffff" };

/**
 * Posture lines on one video: shoulder bar, hip bar, spine against a vertical with an arc, front leg,
 * heel-to-heel bar and head bar, plus a panel of values. Used for both clips in Compare so they read alike.
 * pose: image landmarks ({x, y, ok}, x scaled by aspect). joints: {lShoulder, rShoulder, lHip, rHip, nose,
 * knee: [hip, knee, ankle], heels: [left, right]}. panel: {title, rows: [{label, value, tone}], side}.
 */
export function drawPosture(canvas, video, { pose, aspect, joints, panel = null, lines = true }) {
  const context = prepare(canvas);
  const rect = imageRect(canvas, video);
  if (!rect.width) return;
  const toScreen = (point) => [rect.left + (point.x / aspect) * rect.width, rect.top + point.y * rect.height];
  const seen = (...list) => pose && list.every((joint) => pose[joint]?.ok);
  context.save();
  context.beginPath();
  context.rect(rect.left, rect.top, rect.width, rect.height);
  context.clip();
  context.lineCap = "round";
  const stroke = (color, width, points, dash = []) => {
    context.setLineDash(dash);
    context.strokeStyle = "#0c241bcc";
    context.lineWidth = width + 2.5;
    context.beginPath();
    points.forEach(([x, y], i) => (i ? context.lineTo(x, y) : context.moveTo(x, y)));
    context.stroke();
    context.strokeStyle = color;
    context.lineWidth = width;
    context.stroke();
    context.setLineDash([]);
  };
  const dot = (color, [x, y]) => {
    context.fillStyle = "#0c241b";
    context.beginPath();
    context.arc(x, y, 4.5, 0, Math.PI * 2);
    context.fill();
    context.fillStyle = color;
    context.beginPath();
    context.arc(x, y, 3, 0, Math.PI * 2);
    context.fill();
  };
  /** A bar through two points, extended past each end like a level. */
  const bar = (color, a, b, extend = 0.25) => {
    const [x1, y1] = toScreen(a);
    const [x2, y2] = toScreen(b);
    const dx = (x2 - x1) * extend;
    const dy = (y2 - y1) * extend;
    stroke(color, 3, [[x1 - dx, y1 - dy], [x2 + dx, y2 + dy]]);
    dot(color, [x1, y1]);
    dot(color, [x2, y2]);
  };
  const mid = (a, b) => ({ x: (pose[a].x + pose[b].x) / 2, y: (pose[a].y + pose[b].y) / 2 });
  if (lines && pose) {
    if (seen(joints.lShoulder, joints.rShoulder)) bar(POSTURE.shoulders, pose[joints.lShoulder], pose[joints.rShoulder]);
    if (seen(joints.lHip, joints.rHip)) bar(POSTURE.hips, pose[joints.lHip], pose[joints.rHip], 0.15);
    if (seen(...joints.knee)) {
      const points = joints.knee.map((joint) => toScreen(pose[joint]));
      stroke(POSTURE.knee, 3, points);
      points.forEach((point) => dot(POSTURE.knee, point));
    }
    if (seen(joints.lShoulder, joints.rShoulder, joints.lHip, joints.rHip)) {
      const [hx, hy] = toScreen(mid(joints.lHip, joints.rHip));
      const [sx, sy] = toScreen(mid(joints.lShoulder, joints.rShoulder));
      const length = Math.hypot(sx - hx, sy - hy);
      stroke("#ffffffcc", 1.8, [[hx, hy], [hx, hy - length * 1.1]], [5, 5]);
      stroke(POSTURE.spine, 3.5, [[hx, hy], [sx, sy]]);
      const lean = Math.atan2(sy - hy, sx - hx);
      const up = -Math.PI / 2;
      context.strokeStyle = POSTURE.spine;
      context.lineWidth = 2;
      context.beginPath();
      context.arc(hx, hy, length * 0.3, Math.min(up, lean), Math.max(up, lean));
      context.stroke();
      dot(POSTURE.spine, [hx, hy]);
      dot(POSTURE.spine, [sx, sy]);
    }
    if (seen(...joints.heels)) {
      const [a, b] = joints.heels.map((joint) => toScreen(pose[joint]));
      stroke(POSTURE.feet, 3, [a, b]);
      for (const [x, y] of [a, b]) stroke(POSTURE.feet, 2.5, [[x, y - 8], [x, y + 8]]);
    }
    if (seen(joints.nose, joints.lShoulder, joints.rShoulder)) {
      const [nx, ny] = toScreen(pose[joints.nose]);
      const [x1] = toScreen(pose[joints.lShoulder]);
      const [x2] = toScreen(pose[joints.rShoulder]);
      const half = Math.max(14, Math.abs(x2 - x1) * 0.35);
      stroke(POSTURE.head, 2.2, [[nx - half, ny], [nx + half, ny]]);
    }
  }
  context.restore();
  if (panel) drawPanel(context, rect, panel);
}

const PANEL_TONES = {
  good: { edge: "#7cf29a", text: "#eafff0" },
  off: { edge: "#ffb36b", text: "#ffd9b8" },
  plain: { edge: "#c9d6cf", text: "#eef5ee" },
};

/** A compact value panel in the top corner of the image. */
function drawPanel(context, rect, { title, rows, accent = "#eef5ee" }) {
  const scale = Math.max(0.8, Math.min(1.1, rect.width / 420));
  const line = 19 * scale;
  context.font = `600 ${12.5 * scale}px system-ui, sans-serif`;
  const width = Math.min(rect.width - 12, Math.max(
    context.measureText(title).width,
    ...rows.map((row) => context.measureText(`${row.label}  ${row.value}`).width + 14 * scale),
  ) + 20 * scale);
  const height = line * (rows.length + 1) + 10 * scale;
  const x = rect.left + 6;
  const y = rect.top + 6;
  context.fillStyle = "#0c1a15d9";
  context.beginPath();
  context.roundRect(x, y, width, height, 6);
  context.fill();
  context.textBaseline = "middle";
  context.fillStyle = accent;
  context.fillText(title, x + 10 * scale, y + line * 0.5 + 5 * scale, width - 20 * scale);
  rows.forEach((row, index) => {
    const tone = PANEL_TONES[row.tone] || PANEL_TONES.plain;
    const rowY = y + line * (index + 1.5) + 5 * scale;
    context.fillStyle = row.color || "#c9d6cf";
    context.fillRect(x + 10 * scale, rowY - 1.5, 8 * scale, 3);
    context.font = `${12 * scale}px system-ui, sans-serif`;
    context.fillStyle = "#cfdcd3";
    context.fillText(row.label, x + 22 * scale, rowY);
    context.font = `600 ${12.5 * scale}px system-ui, sans-serif`;
    context.fillStyle = tone.text;
    context.textAlign = "right";
    context.fillText(row.value, x + width - 10 * scale, rowY);
    context.textAlign = "left";
  });
}
