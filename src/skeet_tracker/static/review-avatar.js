// Matte 3D figures driven by body-frame poses: you and a reference, side by side or overlaid, with guns,
// measurement lines (spine vs vertical, shoulders, hips, front knee, heel-to-heel, head height) and value tags.

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

import { J, NOSE_TO_HEEL, TRACKED } from "./pose-data.js?v=2";

const LIMBS = [
  [J.lShoulder, J.lElbow, 0.052], [J.lElbow, J.lWrist, 0.042], [J.rShoulder, J.rElbow, 0.052], [J.rElbow, J.rWrist, 0.042],
  [J.lHip, J.lKnee, 0.075], [J.lKnee, J.lAnkle, 0.056], [J.rHip, J.rKnee, 0.075], [J.rKnee, J.rAnkle, 0.056],
];
const UP = new THREE.Vector3(0, 1, 0);
const DEG = Math.PI / 180;

function figure(material, guideMaterial) {
  const group = new THREE.Group();
  const cylinder = new THREE.CylinderGeometry(1, 1, 1, 18, 1);
  const sphere = new THREE.SphereGeometry(1, 24, 16);
  const limbs = LIMBS.map(([, , radius]) => {
    const mesh = new THREE.Mesh(cylinder, material);
    mesh.userData.radius = radius;
    mesh.castShadow = true;
    group.add(mesh);
    return mesh;
  });
  const joints = [J.lShoulder, J.rShoulder, J.lElbow, J.rElbow, J.lWrist, J.rWrist, J.lKnee, J.rKnee, J.lAnkle, J.rAnkle, J.lHip, J.rHip]
    .map((joint) => {
      const mesh = new THREE.Mesh(sphere, material);
      mesh.userData.joint = joint;
      mesh.castShadow = true;
      group.add(mesh);
      return mesh;
    });
  const torso = new THREE.Mesh(sphere, material);
  const pelvis = new THREE.Mesh(sphere, material);
  const head = new THREE.Mesh(sphere, material);
  const neck = new THREE.Mesh(cylinder, material);
  const waist = new THREE.Mesh(cylinder, material);
  const feet = [new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), material), new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), material)];
  for (const mesh of [torso, pelvis, head, neck, waist, ...feet]) {
    mesh.castShadow = true;
    group.add(mesh);
  }
  const guides = TRACKED.map((joint) => {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(0.022, 12, 8), guideMaterial);
    mesh.userData.joint = joint;
    mesh.renderOrder = 2;
    group.add(mesh);
    return mesh;
  });
  return { group, limbs, joints, torso, pelvis, head, neck, waist, feet, guides };
}

function gunProp(material) {
  const group = new THREE.Group();
  const barrel = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.76, 10), material);
  barrel.position.y = 0.52;
  const rib = new THREE.Mesh(new THREE.BoxGeometry(0.016, 0.76, 0.03), material);
  rib.position.set(0, 0.52, -0.012);
  const action = new THREE.Mesh(new THREE.BoxGeometry(0.04, 0.16, 0.06), material);
  action.position.y = 0.08;
  const stock = new THREE.Mesh(new THREE.BoxGeometry(0.038, 0.36, 0.09), material);
  stock.position.set(0, -0.2, 0.02);
  for (const mesh of [barrel, rib, action, stock]) {
    mesh.castShadow = true;
    group.add(mesh);
  }
  return group;
}

const vector = (point, scale) => new THREE.Vector3(point.x * scale, point.y * scale, point.z * scale);

function placeSegment(mesh, a, b, radius) {
  const span = new THREE.Vector3().subVectors(b, a);
  const length = span.length();
  mesh.position.copy(a).addScaledVector(span, 0.5);
  mesh.quaternion.setFromUnitVectors(UP, span.normalize());
  mesh.scale.set(radius, Math.max(length, 1e-4), radius);
}

function poseFigure(parts, pose, height, { visible, guides }) {
  const scale = height * NOSE_TO_HEEL;
  const p = (joint) => vector(pose[joint], scale);
  LIMBS.forEach(([a, b, radius], index) => placeSegment(parts.limbs[index], p(a), p(b), radius * height / 1.8));
  for (const mesh of parts.joints) {
    mesh.position.copy(p(mesh.userData.joint));
    const big = [J.lHip, J.rHip, J.lShoulder, J.rShoulder].includes(mesh.userData.joint);
    mesh.scale.setScalar((big ? 0.07 : 0.05) * height / 1.8);
  }
  const hips = p(J.lHip).add(p(J.rHip)).multiplyScalar(0.5);
  const shoulders = p(J.lShoulder).add(p(J.rShoulder)).multiplyScalar(0.5);
  const up = new THREE.Vector3().subVectors(shoulders, hips);
  const torsoLength = up.length();
  up.normalize();
  const across = p(J.lShoulder).sub(p(J.rShoulder)).add(p(J.lHip).sub(p(J.rHip)));
  across.addScaledVector(up, -across.dot(up)).normalize();
  const forward = new THREE.Vector3().crossVectors(across, up).normalize();
  const basis = new THREE.Matrix4().makeBasis(across, up, forward);
  const shoulderWidth = p(J.lShoulder).distanceTo(p(J.rShoulder));
  const hipWidth = p(J.lHip).distanceTo(p(J.rHip));
  const unit = height / 1.8;
  // Chest from just under the shoulders, a waist, and a pelvis: a readable torso at phone size.
  parts.torso.quaternion.setFromRotationMatrix(basis);
  parts.torso.position.copy(hips).addScaledVector(up, torsoLength * 0.7);
  parts.torso.scale.set(shoulderWidth * 0.5, torsoLength * 0.33, 0.105 * unit);
  parts.waist.quaternion.copy(parts.torso.quaternion);
  parts.waist.position.copy(hips).addScaledVector(up, torsoLength * 0.38);
  parts.waist.scale.set(hipWidth * 0.62, torsoLength * 0.5, 0.085 * unit);
  parts.pelvis.quaternion.copy(parts.torso.quaternion);
  parts.pelvis.position.copy(hips).addScaledVector(up, torsoLength * 0.06);
  parts.pelvis.scale.set(hipWidth * 0.78, torsoLength * 0.2, 0.095 * unit);
  const nose = p(J.nose);
  const headCenter = nose.clone().addScaledVector(forward, -0.075 * unit).addScaledVector(up, 0.035 * unit);
  parts.head.position.copy(headCenter);
  parts.head.scale.set(0.08, 0.1, 0.09).multiplyScalar(unit);
  placeSegment(parts.neck, shoulders, headCenter.clone().addScaledVector(up, -0.07 * unit), 0.042 * unit);
  [[J.lHeel, J.lToe], [J.rHeel, J.rToe]].forEach(([heel, toe], index) => {
    const a = p(heel);
    const b = p(toe);
    const span = new THREE.Vector3().subVectors(b, a);
    const foot = parts.feet[index];
    foot.position.copy(a).addScaledVector(span, 0.5);
    foot.position.y = Math.max(foot.position.y, 0.035 * height / 1.8);
    foot.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), span.clone().setY(0).normalize());
    foot.scale.set(0.09 * height / 1.8, 0.07 * height / 1.8, Math.max(span.length() * 1.1, 0.12));
  });
  for (const mesh of parts.guides) {
    const joint = mesh.userData.joint;
    mesh.visible = guides;
    mesh.position.copy(p(joint));
    mesh.material = visible?.[joint] === false ? mesh.userData.hiddenMaterial : mesh.userData.shownMaterial;
  }
}

/**
 * Place a gun: grip at the trigger hand, barrel out through the front hand, stock back toward the shoulder.
 * Works in the low gun ready position and when mounted. Real size, not scaled to the shooter.
 */
function poseGun(gun, pose, height, handedness) {
  const scale = height * NOSE_TO_HEEL;
  const right = handedness !== "left";
  const trigger = vector(pose[right ? J.rWrist : J.lWrist], scale);
  const front = vector(pose[right ? J.lWrist : J.rWrist], scale);
  const direction = new THREE.Vector3().subVectors(front, trigger);
  if (direction.length() < 0.08) {
    gun.visible = false;
    return;
  }
  gun.position.copy(trigger);
  gun.quaternion.setFromUnitVectors(UP, direction.normalize());
}

/** Thin always-on-top bars for measurement lines, and the arc for the spine angle. */
function measureKit(colors) {
  const group = new THREE.Group();
  const cylinder = new THREE.CylinderGeometry(1, 1, 1, 8, 1);
  const material = (color, opacity = 1) => new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true, opacity });
  const bar = (color, radius, opacity) => {
    const mesh = new THREE.Mesh(cylinder, material(color, opacity));
    mesh.userData.radius = radius;
    mesh.renderOrder = 4;
    group.add(mesh);
    return mesh;
  };
  const kit = {
    group,
    spine: bar(colors.spine, 0.011),
    vertical: bar(0xffffff, 0.006, 0.55),
    arc: Array.from({ length: 10 }, () => bar(colors.spine, 0.006)),
    shoulders: bar(colors.shoulders, 0.009),
    hips: bar(colors.hips, 0.008, 0.8),
    thigh: bar(colors.knee, 0.01),
    shin: bar(colors.knee, 0.01),
    feet: bar(colors.feet, 0.011),
    ticks: [bar(colors.feet, 0.008), bar(colors.feet, 0.008)],
    head: bar(colors.head, 0.006, 0.8),
  };
  return kit;
}

function poseKit(kit, pose, height, handedness) {
  const scale = height * NOSE_TO_HEEL;
  const p = (joint) => vector(pose[joint], scale);
  const mid = (a, b) => p(a).add(p(b)).multiplyScalar(0.5);
  const put = (mesh, a, b) => placeSegment(mesh, a, b, mesh.userData.radius);
  const hips = mid(J.lHip, J.rHip);
  const shoulders = mid(J.lShoulder, J.rShoulder);
  const spine = new THREE.Vector3().subVectors(shoulders, hips);
  const length = spine.length();
  put(kit.spine, hips, shoulders);
  put(kit.vertical, hips, hips.clone().addScaledVector(UP, length * 1.05));
  // Arc from vertical to the spine, a third of the way up.
  const direction = spine.clone().normalize();
  const radius = length * 0.32;
  const angle = UP.angleTo(direction);
  const axis = new THREE.Vector3().crossVectors(UP, direction);
  if (axis.length() < 1e-4) axis.set(1, 0, 0);
  axis.normalize();
  const at = (t) => hips.clone().addScaledVector(UP.clone().applyAxisAngle(axis, angle * t), radius);
  kit.arc.forEach((mesh, index) => {
    mesh.visible = angle > 2 * DEG;
    if (mesh.visible) put(mesh, at(index / kit.arc.length), at((index + 1) / kit.arc.length));
  });
  put(kit.shoulders, p(J.lShoulder), p(J.rShoulder));
  put(kit.hips, p(J.lHip), p(J.rHip));
  const right = handedness !== "left";
  put(kit.thigh, p(right ? J.lHip : J.rHip), p(right ? J.lKnee : J.rKnee));
  put(kit.shin, p(right ? J.lKnee : J.rKnee), p(right ? J.lAnkle : J.rAnkle));
  const floor = (point) => point.setY(0.012);
  const heels = [floor(p(J.lHeel)), floor(p(J.rHeel))];
  put(kit.feet, heels[0], heels[1]);
  kit.ticks.forEach((mesh, index) => put(mesh, heels[index], heels[index].clone().setY(0.09)));
  const nose = p(J.nose);
  const across = p(J.lShoulder).sub(p(J.rShoulder)).setY(0).normalize().multiplyScalar(0.14);
  put(kit.head, nose.clone().sub(across), nose.clone().add(across));
  return {
    spine: shoulders, shoulderTurn: p(right ? J.lShoulder : J.rShoulder), frontKnee: p(right ? J.lKnee : J.rKnee),
    stance: heels[0].clone().add(heels[1]).multiplyScalar(0.5), headLift: nose, name: nose.clone().setY(nose.y + 0.22),
  };
}

export function createAvatar(container) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  container.append(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.05, 50);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0.95, 0);
  controls.enableDamping = true;
  controls.minDistance = 1.5;
  controls.maxDistance = 10;
  controls.maxPolarAngle = Math.PI * 0.53;

  scene.add(new THREE.HemisphereLight(0xf2f5ef, 0x3b4a43, 1.4));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(1.6, 4, 2.4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -2, right: 2, top: 2.5, bottom: -1, near: 0.5, far: 10 });
  scene.add(sun);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(2.2, 64), new THREE.MeshStandardMaterial({ color: 0x31443c, roughness: 1 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);
  const grid = new THREE.GridHelper(4.4, 22, 0x6f8a7d, 0x4a5f55);
  grid.position.y = 0.002;
  grid.material.transparent = true;
  grid.material.opacity = 0.35;
  scene.add(grid);

  const skin = new THREE.MeshStandardMaterial({ color: 0xc8ccc6, roughness: 0.82, metalness: 0 });
  const ghost = new THREE.MeshStandardMaterial({ color: 0xff9b54, roughness: 0.9, transparent: true, opacity: 0.42, depthWrite: false });
  const shown = new THREE.MeshBasicMaterial({ color: 0x7cf29a, depthTest: false });
  const hidden = new THREE.MeshBasicMaterial({ color: 0x8a948f, depthTest: false, transparent: true, opacity: 0.6 });
  const mine = figure(skin, shown);
  const reference = figure(ghost, shown);
  for (const parts of [mine, reference]) {
    for (const mesh of parts.guides) Object.assign(mesh.userData, { shownMaterial: shown, hiddenMaterial: hidden });
  }
  for (const mesh of reference.guides) mesh.visible = false;
  scene.add(mine.group, reference.group);
  const gunMaterial = new THREE.MeshStandardMaterial({ color: 0x3a3631, roughness: 0.6 });
  const gun = gunProp(gunMaterial);
  const referenceGun = gunProp(new THREE.MeshStandardMaterial({ color: 0x7a4a26, roughness: 0.6 }));
  mine.group.add(gun);
  reference.group.add(referenceGun);
  const COLORS = { spine: 0xffd34d, shoulders: 0x5fd4ff, hips: 0x5fd4ff, knee: 0xc792ff, feet: 0xffd34d, head: 0xffffff };
  const kits = { mine: measureKit(COLORS), reference: measureKit(COLORS) };
  mine.group.add(kits.mine.group);
  reference.group.add(kits.reference.group);
  // Text tags in HTML, placed over the canvas by projecting 3D anchors each frame.
  const tagLayer = document.createElement("div");
  tagLayer.className = "vr-avatar-tags";
  container.append(tagLayer);
  const tags = { mine: new Map(), reference: new Map() };
  let anchors = { mine: {}, reference: {} };
  let layout = "side";
  const offset = { mine: new THREE.Vector3(), reference: new THREE.Vector3() };

  let frame = 0;
  let disposed = false;
  let view = { azimuth: 0, tilt: 8 };
  function setView(azimuth, tilt = 8, distance = 5.4) {
    view = { azimuth, tilt };
    const theta = azimuth * DEG;
    const phi = tilt * DEG;
    camera.position.set(
      controls.target.x + Math.sin(theta) * Math.cos(phi) * distance,
      controls.target.y + Math.sin(phi) * distance,
      controls.target.z + Math.cos(theta) * Math.cos(phi) * distance,
    );
    controls.update();
  }
  setView(0);

  function resize() {
    const { width, height } = container.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    renderer.domElement.style.width = "100%";
    renderer.domElement.style.height = "100%";
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();

  /** Keep the two figures apart across the screen from any orbit angle, so neither hides the other. */
  function placeFigures() {
    const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0).setY(0);
    if (right.length() < 1e-3) right.set(1, 0, 0);
    right.normalize();
    const apart = layout === "side" && mine.group.visible && reference.group.visible ? 0.6 : 0;
    offset.mine.copy(right).multiplyScalar(-apart);
    offset.reference.copy(right).multiplyScalar(apart);
    mine.group.position.lerp(offset.mine, 0.25);
    reference.group.position.lerp(offset.reference, 0.25);
  }

  const projected = new THREE.Vector3();
  /** Pin each tag next to its 3D point: yours to the left, the reference to the right, stacked so none overlap. */
  function placeTags() {
    const { width, height } = container.getBoundingClientRect();
    for (const who of ["mine", "reference"]) {
      const group = who === "mine" ? mine.group : reference.group;
      const placed = [];
      for (const [key, element] of tags[who]) {
        const anchor = anchors[who][key];
        if (!anchor || !group.visible || element.hidden) {
          element.style.visibility = "hidden";
          continue;
        }
        projected.copy(anchor).add(group.position).project(camera);
        if (projected.z > 1) {
          element.style.visibility = "hidden";
          continue;
        }
        const x = ((projected.x + 1) / 2) * width;
        const y = ((1 - projected.y) / 2) * height;
        const w = element.offsetWidth;
        const h = element.offsetHeight;
        const name = key === "name";
        let left = name ? x - w / 2 : who === "mine" ? x - w - 10 : x + 10;
        left = Math.max(4, Math.min(width - w - 4, left));
        placed.push({ element, left, top: name ? y - h : y - h / 2, h, name });
      }
      // Names stay put; the value tags are pushed down just enough to clear each other.
      const values = placed.filter((tag) => !tag.name).sort((a, b) => a.top - b.top);
      let floor = -Infinity;
      for (const tag of values) {
        tag.top = Math.max(tag.top, floor + 3);
        floor = tag.top + tag.h;
      }
      for (const { element, left, top, h } of placed) {
        element.style.visibility = "visible";
        element.style.left = `${left}px`;
        element.style.top = `${Math.max(2, Math.min(height - h - 2, top))}px`;
      }
    }
  }

  function setTags(who, list) {
    const map = tags[who];
    const keys = new Set(list.map((tag) => tag.key));
    for (const [key, element] of map) {
      if (!keys.has(key)) {
        element.remove();
        map.delete(key);
      }
    }
    for (const tag of list) {
      let element = map.get(tag.key);
      if (!element) {
        element = document.createElement("span");
        map.set(tag.key, element);
        tagLayer.append(element);
      }
      element.className = `vr-tag vr-tag-${who} vr-tag-${tag.tone || "plain"}${tag.key === "name" ? " vr-tag-name" : ""}`;
      element.textContent = tag.text;
      element.hidden = false;
    }
  }

  function loop() {
    if (disposed) return;
    controls.update();
    placeFigures();
    renderer.render(scene, camera);
    placeTags();
    frame = requestAnimationFrame(loop);
  }
  loop();

  return {
    controls,
    /** The current orbit as {azimuth, tilt} in degrees. */
    getView() {
      const offset = new THREE.Vector3().subVectors(camera.position, controls.target);
      const distance = offset.length();
      return {
        azimuth: Math.round(Math.atan2(offset.x, offset.z) / DEG),
        tilt: Math.round(Math.asin(offset.y / distance) / DEG),
      };
    },
    setView,
    /**
     * Pose both figures. `tags` = {mine: [{key, text, tone}], reference: [...]}; keys anchor to
     * spine, shoulderTurn, frontKnee, stance, headLift or name.
     */
    update({
      mine: minePose, reference: referencePose, mineHeight = 1.75, referenceHeight = 1.8, visible, guides = true,
      gun: showGun = true, handedness = "right", referenceHandedness = "right", layout: nextLayout = "side",
      lines = true, tags: nextTags = { mine: [], reference: [] },
    }) {
      layout = nextLayout;
      ghost.opacity = layout === "side" ? 0.88 : 0.42;
      ghost.depthWrite = layout === "side";
      mine.group.visible = Boolean(minePose);
      if (minePose) poseFigure(mine, minePose, mineHeight, { visible, guides });
      reference.group.visible = Boolean(referencePose);
      if (referencePose) poseFigure(reference, referencePose, referenceHeight, { guides: false });
      gun.visible = Boolean(showGun && minePose);
      if (gun.visible) poseGun(gun, minePose, mineHeight, handedness);
      referenceGun.visible = Boolean(showGun && referencePose);
      if (referenceGun.visible) poseGun(referenceGun, referencePose, referenceHeight, referenceHandedness);
      kits.mine.group.visible = Boolean(lines && minePose);
      kits.reference.group.visible = Boolean(lines && referencePose);
      anchors = {
        mine: minePose ? poseKit(kits.mine, minePose, mineHeight, handedness) : {},
        reference: referencePose ? poseKit(kits.reference, referencePose, referenceHeight, referenceHandedness) : {},
      };
      setTags("mine", minePose ? nextTags.mine || [] : []);
      setTags("reference", referencePose ? nextTags.reference || [] : []);
      const center = minePose || referencePose;
      if (center) {
        const height = (minePose ? mineHeight : referenceHeight) * NOSE_TO_HEEL;
        const hips = (center[J.lHip].y + center[J.rHip].y) / 2 * height;
        controls.target.y += (hips - controls.target.y) * 0.2;
      }
    },
    snapshot() {
      renderer.render(scene, camera);
      return renderer.domElement.toDataURL("image/png");
    },
    dispose() {
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      tagLayer.remove();
    },
    get view() { return view; },
  };
}
