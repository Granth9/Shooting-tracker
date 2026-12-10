const PELVIS = [0, 0.96, 0];
const CHEST = [0, 1.38, 0.015];
const HEAD = [0, 1.72, 0.025];
const FEET = [[-0.14, 0.055, 0.06], [0.14, 0.055, 0.06]];
const model = [];

function ellipsoid(center, radii, axis = [0, 1, 0]) {
  const [ax, ay, az] = axis.map((value) => value / Math.hypot(...axis));
  const lateral = [ay, -ax, 0];
  const length = Math.hypot(...lateral);
  const [lx, ly, lz] = length ? lateral.map((value) => value / length) : [1, 0, 0];
  const forward = [ly * az - lz * ay, lz * ax - lx * az, lx * ay - ly * ax];
  const unit = (latitude, longitude) => [
    Math.cos(latitude) * Math.cos(longitude), Math.sin(latitude),
    Math.cos(latitude) * Math.sin(longitude),
  ];
  const point = (normal, origin, scale) => origin.map((value, index) =>
    value + normal[0] * scale[0] * [lx, ly, lz][index] +
    normal[1] * scale[1] * [ax, ay, az][index] + normal[2] * scale[2] * forward[index]
  );
  const rows = 12;
  const columns = 22;
  for (let row = 0; row < rows; row += 1) {
    const bottom = Math.PI * (row / rows - 0.5);
    const top = Math.PI * ((row + 1) / rows - 0.5);
    for (let column = 0; column < columns; column += 1) {
      const left = Math.PI * 2 * column / columns;
      const right = Math.PI * 2 * (column + 1) / columns;
      const vertices = [unit(bottom, left), unit(bottom, right), unit(top, right), unit(top, left)];
      model.push({
        points: vertices.map((vertex) => point(vertex, center, radii)),
        normal: point(unit((bottom + top) / 2, (left + right) / 2), [0, 0, 0],
          radii.map((radius) => 1 / radius)),
      });
    }
  }
}

function limb(start, end, width, depth) {
  const span = end.map((value, axis) => value - start[axis]);
  ellipsoid(start.map((value, axis) => value + span[axis] / 2),
    [width, Math.hypot(...span) / 2 + width * 0.55, depth], span);
}

ellipsoid(HEAD, [0.085, 0.113, 0.087]);
ellipsoid([0, 1.57, 0.014], [0.057, 0.095, 0.06]);
ellipsoid(CHEST, [0.216, 0.198, 0.116]);
ellipsoid([0, 1.17, 0.012], [0.157, 0.202, 0.101]);
ellipsoid(PELVIS, [0.19, 0.146, 0.112]);
for (const side of [-1, 1]) {
  const shoulder = [side * 0.195, 1.44, 0.02];
  const elbow = [side * 0.254, 1.17, -0.015];
  const wrist = [side * 0.27, 0.956, 0.02];
  const hand = [side * 0.274, 0.879, 0.032];
  const hip = [side * 0.105, 0.93, 0];
  const knee = [side * 0.138, 0.52, 0.026];
  const ankle = [side * 0.14, 0.106, 0.003];
  limb(shoulder, elbow, 0.067, 0.069);
  limb(elbow, wrist, 0.048, 0.048);
  limb(wrist, hand, 0.035, 0.025);
  limb(hip, knee, 0.098, 0.094);
  limb(knee, ankle, 0.068, 0.073);
  ellipsoid(FEET[side === 1 ? 1 : 0], [0.056, 0.049, 0.113]);
}

export const DEFAULT_CAMERA = {
  azimuth: 0, tilt: 0, zoom: 100, x: 0, y: 0, opacity: 65,
  locked: false, stick: false, guide: "whole",
};

export function drawMannequin(canvas, camera, video) {
  const context = canvas.getContext("2d");
  const { width, height } = canvas.getBoundingClientRect();
  if (!context || !width || !height) return;

  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  const overlay = Boolean(video);
  const azimuth = camera.azimuth * Math.PI / 180;
  const tilt = camera.tilt * Math.PI / 180;
  const cos = Math.cos(azimuth);
  const sin = Math.sin(azimuth);
  const tiltCos = Math.cos(tilt);
  const tiltSin = Math.sin(tilt);
  const rotate = ([x, y, z]) => {
    const depth = z * cos - x * sin;
    return [x * cos + z * sin, y * tiltCos - depth * tiltSin, y * tiltSin + depth * tiltCos];
  };

  const aspect = video?.videoWidth / video?.videoHeight;
  const viewWidth = overlay && aspect ? Math.min(width, height * aspect) : width;
  const viewHeight = overlay && aspect ? Math.min(height, width / aspect) : height;
  const scale = Math.min(viewHeight / 2.12, viewWidth / 1.22) * camera.zoom / 100;
  const centerX = width / 2 + (overlay ? viewWidth * camera.x / 100 : 0);
  const centerY = height / 2 + (overlay ? viewHeight * camera.y / 100 : 0);
  const project = ([x, y, z]) => {
    const [rx, ry, depth] = rotate([x, y - 0.92, z]);
    return [centerX + rx * scale, centerY - ry * scale, depth];
  };
  const path = (points, close = false) => {
    context.beginPath();
    context.moveTo(points[0][0], points[0][1]);
    for (const [x, y] of points.slice(1)) context.lineTo(x, y);
    if (close) context.closePath();
  };
  const line = (a, b, color, weight = 1) => {
    path([project(a), project(b)]);
    context.strokeStyle = color;
    context.lineWidth = weight;
    context.stroke();
  };

  context.lineCap = "round";
  if (!overlay) {
    const [floorX, floorY] = project([0, 0, 0]);
    const shadow = context.createRadialGradient(floorX, floorY, 2, floorX, floorY, scale * 0.57);
    shadow.addColorStop(0, "#101d19a8");
    shadow.addColorStop(1, "#101d1900");
    context.fillStyle = shadow;
    context.fillRect(0, 0, width, height);
    for (let tick = -6; tick <= 6; tick += 1) {
      const distance = tick * 0.17;
      line([distance, 0, -1], [distance, 0, 1], "#b5cabb1e");
      line([-1, 0, distance], [1, 0, distance], "#b5cabb1e");
    }
    const faces = [];
    for (const face of model) {
      const normal = rotate(face.normal);
      if (normal[2] <= 0) continue;
      const points = face.points.map(project);
      const shade = Math.max(0, (-normal[0] * 0.32 + normal[1] * 0.62 + normal[2] * 0.72) /
        Math.hypot(...normal));
      const intensity = Math.round(87 + 108 * shade);
      faces.push({ points, depth: points.reduce((sum, point) => sum + point[2], 0), intensity });
    }
    faces.sort((a, b) => a.depth - b.depth);
    for (const { points, intensity } of faces) {
      const color = `rgb(${intensity}, ${intensity + 9}, ${intensity + 7})`;
      path(points, true);
      context.fillStyle = color;
      context.strokeStyle = color;
      context.lineWidth = 0.55;
      context.fill();
      context.stroke();
    }
    if (camera.stick) line([0.46, 0.01, 0.09], [0.42, 1.02, 0.09], "#d4ccb6", 4);
  }

  if (overlay) {
    context.beginPath();
    context.rect((width - viewWidth) / 2, (height - viewHeight) / 2, viewWidth, viewHeight);
    context.clip();
    context.globalAlpha = camera.opacity / 100;
  }
  const guides = [];
  if (camera.guide !== "feet") {
    guides.push([PELVIS, CHEST], [[-0.19, 1.44, 0.02], [0.19, 1.44, 0.02]]);
  }
  if (camera.guide !== "torso") guides.push(FEET);
  for (const [start, end] of guides) {
    line(start, end, "#0c241b", 5);
    line(start, end, "#b8f1b9", 2.5);
    for (const point of [start, end]) {
      const [x, y] = project(point);
      context.fillStyle = "#e1f9dc";
      context.beginPath();
      context.arc(x, y, 3, 0, Math.PI * 2);
      context.fill();
    }
  }
}
