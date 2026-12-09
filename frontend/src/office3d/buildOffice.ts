import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { OfficeMaterials } from "./materials";
import {
  makeArtTexture,
  makeCoffeeSignTexture,
  makeOutdoorTexture,
  makeRugTexture,
  makeScreenTexture,
  makeShowcaseTexture,
  makeWallLogoTexture,
} from "./textures";

export interface SeatAnchor {
  position: THREE.Vector3;
  facing: number;
}

export interface OfficeRefs {
  group: THREE.Group;
  coffeeSpots: SeatAnchor[];
  meetingSeats: SeatAnchor[];
  ownerSeat: SeatAnchor;
  seats: Record<string, SeatAnchor>;
  focusPoints: Record<string, THREE.Vector3>;
  dynamicWorkstations: Map<string, THREE.Group>;
  materials: OfficeMaterials;
  tvScreen: THREE.Mesh;
  tvUpdate: (data: import("./textures").TvShowcaseData | null) => void;
}

function place<T extends THREE.Object3D>(object: T, x: number, y: number, z: number, ry = 0): T {
  object.position.set(x, y, z);
  object.rotation.y = ry;
  return object;
}

function box(
  parent: THREE.Object3D,
  material: THREE.Material,
  width: number,
  height: number,
  depth: number,
  x: number,
  y: number,
  z: number,
  ry = 0,
  cast = true,
): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(width, height, depth), material);
  mesh.position.set(x, y, z);
  mesh.rotation.y = ry;
  mesh.castShadow = cast;
  mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}

function rounded(
  parent: THREE.Object3D,
  material: THREE.Material,
  width: number,
  height: number,
  depth: number,
  radius: number,
  x: number,
  y: number,
  z: number,
  ry = 0,
): THREE.Mesh {
  const mesh = new THREE.Mesh(new RoundedBoxGeometry(width, height, depth, 3, radius), material);
  mesh.position.set(x, y, z);
  mesh.rotation.y = ry;
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}

function cylinder(
  parent: THREE.Object3D,
  material: THREE.Material,
  radiusTop: number,
  radiusBottom: number,
  height: number,
  x: number,
  y: number,
  z: number,
  segments = 18,
  cast = true,
): THREE.Mesh {
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(radiusTop, radiusBottom, height, segments),
    material,
  );
  mesh.position.set(x, y, z);
  mesh.castShadow = cast;
  mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}

function plane(
  parent: THREE.Object3D,
  material: THREE.Material,
  width: number,
  height: number,
  x: number,
  y: number,
  z: number,
  ry = 0,
  rx = 0,
  cast = false,
): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, height), material);
  mesh.position.set(x, y, z);
  mesh.rotation.set(rx, ry, 0);
  mesh.castShadow = cast;
  mesh.receiveShadow = false;
  parent.add(mesh);
  return mesh;
}

function screenMaterial(kind: "code" | "dashboard" | "terminal" | "qa"): THREE.MeshBasicMaterial {
  return new THREE.MeshBasicMaterial({ map: makeScreenTexture(kind), toneMapped: false });
}

function makeMonitor(kind: "code" | "dashboard" | "terminal" | "qa", scale = 1): THREE.Group {
  const group = new THREE.Group();
  const black = new THREE.MeshStandardMaterial({ color: 0x141a20, roughness: 0.42, metalness: 0.55 });
  rounded(group, black, 0.34, 0.025, 0.22, 0.01, 0, 0.015, 0);
  box(group, black, 0.06, 0.16, 0.05, 0, 0.1, -0.02);
  rounded(group, black, 0.66, 0.4, 0.045, 0.018, 0, 0.36, -0.01);
  const screen = plane(group, screenMaterial(kind), 0.61, 0.345, 0, 0.36, 0.014);
  screen.renderOrder = 2;
  group.scale.setScalar(scale);
  return group;
}

function makeOfficeChair(materials: OfficeMaterials, executive = false): THREE.Group {
  const group = new THREE.Group();
  const seat = rounded(group, materials.fabric, 0.52, 0.1, 0.5, 0.05, 0, 0.47, 0);
  seat.rotation.x = -0.02;
  const back = rounded(group, materials.fabric, 0.5, executive ? 0.76 : 0.52, 0.1, 0.05, 0, executive ? 0.93 : 0.79, 0.24);
  back.rotation.x = 0.11;
  rounded(group, materials.metal, 0.09, 0.07, 0.36, 0.02, 0, 0.4, 0.05);
  cylinder(group, materials.metal, 0.035, 0.035, 0.34, 0, 0.2, 0, 10);
  for (let i = 0; i < 5; i += 1) {
    const angle = (Math.PI * 2 * i) / 5;
    const leg = new THREE.Mesh(new THREE.BoxGeometry(0.23, 0.035, 0.045), materials.metal);
    leg.position.set(Math.cos(angle) * 0.14, 0.07, Math.sin(angle) * 0.14);
    leg.rotation.y = -angle;
    leg.castShadow = true;
    group.add(leg);
    const caster = new THREE.Mesh(new THREE.SphereGeometry(0.035, 10, 8), materials.black);
    caster.position.set(Math.cos(angle) * 0.27, 0.035, Math.sin(angle) * 0.27);
    caster.castShadow = true;
    group.add(caster);
  }
  const armGeometry = new THREE.BoxGeometry(0.04, 0.22, 0.32);
  for (const side of [-1, 1]) {
    const arm = new THREE.Mesh(armGeometry, materials.metal);
    arm.position.set(side * 0.29, 0.6, 0.04);
    arm.castShadow = true;
    group.add(arm);
    rounded(group, materials.leather, 0.06, 0.04, 0.28, 0.015, side * 0.29, 0.71, 0.02);
  }
  return group;
}

function makeWorkstation(
  materials: OfficeMaterials,
  options: {
    x: number;
    z: number;
    facing: number;
    dual: boolean;
    kinds: Array<"code" | "dashboard" | "terminal" | "qa">;
    executiveChair?: boolean;
  },
): { group: THREE.Group; seat: SeatAnchor } {
  const group = new THREE.Group();
  group.position.set(options.x, 0, options.z);
  group.rotation.y = options.facing;

  const width = options.dual ? 2.75 : 2.35;
  box(group, materials.wood, width, 0.075, 1.02, 0, 0.735, 0);
  box(group, materials.woodDark, width - 0.12, 0.035, 0.9, 0, 0.69, 0);
  for (const side of [-1, 1]) {
    box(group, materials.metal, 0.055, 0.7, 0.86, side * (width / 2 - 0.14), 0.35, 0);
  }
  box(group, materials.metal, width - 0.4, 0.42, 0.04, 0, 0.45, -0.4);
  box(group, materials.wood, width - 0.1, 0.03, 0.82, 0, 0.42, -0.02);

  const kinds = options.kinds;
  const positions = options.dual ? [-0.66, 0.66] : [0];
  positions.forEach((offset, index) => {
    const monitor = makeMonitor(kinds[index % kinds.length], options.dual ? 0.92 : 1);
    monitor.position.set(offset, 0.79, -0.16);
    monitor.rotation.y = 0;
    group.add(monitor);
  });

  rounded(group, materials.black, 0.5, 0.025, 0.17, 0.012, 0, 0.785, 0.34);
  for (let row = 0; row < 3; row += 1) {
    for (let col = 0; col < 10; col += 1) {
      box(group, materials.metal, 0.03, 0.012, 0.026, -0.2 + col * 0.044, 0.8, 0.29 + row * 0.036);
    }
  }
  rounded(group, materials.black, 0.07, 0.02, 0.12, 0.02, 0.5, 0.79, 0.34);
  cylinder(group, materials.ceramic, 0.045, 0.038, 0.09, -0.86, 0.815, 0.33);
  cylinder(group, materials.black, 0.04, 0.04, 0.005, -0.86, 0.865, 0.33);
  box(group, materials.paper, 0.3, 0.006, 0.21, 0.92, 0.778, 0.25, 0.22);
  box(group, materials.paper, 0.26, 0.006, 0.19, 0.86, 0.784, 0.22, -0.12);

  const tower = rounded(group, materials.black, 0.24, 0.56, 0.48, 0.018, width / 2 - 0.42, 0.31, 0.05);
  tower.castShadow = true;
  for (let i = 0; i < 3; i += 1) {
    box(group, materials.metal, 0.19, 0.008, 0.012, width / 2 - 0.42, 0.48 - i * 0.045, 0.295);
  }
  const drawer = rounded(group, materials.metal, 0.44, 0.52, 0.52, 0.02, -width / 2 + 0.36, 0.28, 0.04);
  drawer.castShadow = true;
  for (let i = 0; i < 3; i += 1) {
    box(group, materials.black, 0.38, 0.012, 0.012, -width / 2 + 0.36, 0.16 + i * 0.16, 0.305);
  }

  const chair = makeOfficeChair(materials, options.executiveChair);
  chair.position.set(0, 0, 0.84);
  group.add(chair);

  const seatPosition = new THREE.Vector3(0, 0, 0.84).applyAxisAngle(new THREE.Vector3(0, 1, 0), options.facing);
  return {
    group,
    seat: {
      position: new THREE.Vector3(options.x, 0, options.z).add(seatPosition),
      facing: options.facing + Math.PI,
    },
  };
}

function makePlant(materials: OfficeMaterials, height: number, potRadius = 0.26): THREE.Group {
  const group = new THREE.Group();
  const potHeight = height * 0.26;
  cylinder(group, materials.ceramic, potRadius, potRadius * 0.82, potHeight, 0, potHeight / 2, 0, 20);
  cylinder(group, materials.soil, potRadius * 0.88, potRadius * 0.88, 0.03, 0, potHeight - 0.01, 0, 18, false);
  const leafMaterial = Math.random() > 0.5 ? materials.plant : materials.plantDark;
  const stems = 8 + Math.floor(height * 3);
  for (let i = 0; i < stems; i += 1) {
    const angle = (i / stems) * Math.PI * 2 + Math.random() * 0.6;
    const reach = 0.12 + Math.random() * potRadius * 1.3;
    const start = potHeight - 0.02;
    const top = potHeight + height * (0.38 + Math.random() * 0.48);
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.012, top - start, 5), materials.plantDark);
    stem.position.set(Math.cos(angle) * reach * 0.35, (top + start) / 2, Math.sin(angle) * reach * 0.35);
    stem.rotation.z = Math.cos(angle) * 0.18;
    stem.rotation.x = Math.sin(angle) * 0.18;
    group.add(stem);
    const leaf = new THREE.Mesh(new THREE.SphereGeometry(1, 7, 4), leafMaterial);
    leaf.scale.set(0.085 + Math.random() * 0.05, 0.3 + Math.random() * 0.18, 0.012);
    leaf.position.set(Math.cos(angle) * reach, top, Math.sin(angle) * reach);
    leaf.rotation.y = -angle + Math.PI / 2;
    leaf.rotation.z = -0.5 - Math.random() * 0.45;
    leaf.castShadow = true;
    group.add(leaf);
  }
  return group;
}

function makeSofa(materials: OfficeMaterials, width: number, light = true): THREE.Group {
  const group = new THREE.Group();
  const fabric = light ? materials.fabricLight : materials.fabric;
  rounded(group, fabric, width, 0.36, 0.9, 0.09, 0, 0.28, 0);
  rounded(group, fabric, width - 0.28, 0.16, 0.7, 0.06, 0, 0.49, 0.06);
  const cushionWidth = (width - 0.36) / 2;
  for (const side of [-1, 1]) {
    rounded(group, fabric, cushionWidth, 0.12, 0.66, 0.05, side * (cushionWidth / 2 + 0.04), 0.55, 0.07);
  }
  const back = rounded(group, fabric, width, 0.6, 0.22, 0.08, 0, 0.72, -0.36);
  back.rotation.x = -0.08;
  for (const side of [-1, 1]) {
    rounded(group, fabric, 0.18, 0.42, 0.92, 0.08, side * (width / 2 - 0.05), 0.45, 0);
  }
  for (const x of [-width / 2 + 0.18, width / 2 - 0.18]) {
    for (const z of [-0.3, 0.3]) {
      cylinder(group, materials.metal, 0.025, 0.025, 0.12, x, 0.06, z, 8);
    }
  }
  const pillow = rounded(group, materials.fabric, 0.42, 0.34, 0.14, 0.08, width * 0.22, 0.66, -0.24);
  pillow.rotation.z = 0.16;
  return group;
}

function addGlassWall(
  parent: THREE.Object3D,
  materials: OfficeMaterials,
  axis: "x" | "z",
  fixed: number,
  start: number,
  end: number,
  height: number,
  gap?: [number, number],
): void {
  const frame = 0.03;
  const sections: Array<[number, number]> = [];
  if (gap) {
    sections.push([start, gap[0]], [gap[1], end]);
  } else {
    sections.push([start, end]);
  }
  for (const [from, to] of sections) {
    if (to - from < 0.1) continue;
    const middle = (from + to) / 2;
    const length = to - from;
    if (axis === "x") {
      box(parent, materials.glass, length, height, 0.02, middle, height / 2, fixed, 0, false);
      box(parent, materials.glassFrame, length, frame, 0.04, middle, 0.03, fixed);
      box(parent, materials.glassFrame, length, frame, 0.04, middle, height, fixed);
    } else {
      box(parent, materials.glass, 0.02, height, length, fixed, height / 2, middle, 0, false);
      box(parent, materials.glassFrame, 0.04, frame, length, fixed, 0.03, middle);
      box(parent, materials.glassFrame, 0.04, frame, length, fixed, height, middle);
    }
    const count = Math.max(1, Math.round(length / 2.1));
    for (let i = 0; i <= count; i += 1) {
      const position = from + (length * i) / count;
      if (axis === "x") box(parent, materials.glassFrame, frame * 0.9, height, 0.035, position, height / 2, fixed);
      else box(parent, materials.glassFrame, 0.035, height, frame * 0.9, fixed, height / 2, position);
    }
  }
}

function addPendant(parent: THREE.Object3D, materials: OfficeMaterials, x: number, z: number, drop: number, radius = 0.16): void {
  const group = new THREE.Group();
  cylinder(group, materials.metal, 0.008, 0.008, drop, 0, -drop / 2, 0, 6, false);
  const shade = new THREE.Mesh(new THREE.ConeGeometry(radius, radius * 0.6, 18, 1, true), materials.metal);
  shade.position.y = -drop;
  shade.rotation.x = Math.PI;
  shade.castShadow = true;
  group.add(shade);
  const bulb = new THREE.Mesh(new THREE.SphereGeometry(radius * 0.36, 12, 8), materials.lamp);
  bulb.position.y = -drop - 0.035;
  group.add(bulb);
  group.position.set(x, 3.35, z);
  parent.add(group);
}

function addArt(parent: THREE.Object3D, materials: OfficeMaterials, x: number, y: number, z: number, width: number, height: number, seed: number, ry = 0): void {
  const group = new THREE.Group();
  const artMaterial = new THREE.MeshStandardMaterial({ map: makeArtTexture(seed), roughness: 0.8 });
  box(group, materials.woodDark, width + 0.08, height + 0.08, 0.04, 0, 0, 0);
  plane(group, artMaterial, width, height, 0, 0, 0.025);
  group.position.set(x, y, z);
  group.rotation.y = ry;
  parent.add(group);
}

function makeCoffeeMachine(materials: OfficeMaterials): THREE.Group {
  const group = new THREE.Group();
  rounded(group, materials.brushedMetal, 0.42, 0.46, 0.34, 0.05, 0, 0.25, 0);
  box(group, materials.black, 0.3, 0.16, 0.06, 0, 0.23, 0.18);
  box(group, materials.metal, 0.05, 0.09, 0.05, 0, 0.12, 0.2);
  cylinder(group, materials.black, 0.045, 0.04, 0.08, -0.17, 0.53, 0.02);
  for (let i = 0; i < 2; i += 1) {
    cylinder(group, materials.brushedMetal, 0.035, 0.035, 0.04, -0.12 + i * 0.12, 0.54, -0.08);
  }
  box(group, materials.green, 0.08, 0.012, 0.005, 0.1, 0.4, 0.176, 0, false);
  return group;
}

export function buildOffice(materials: OfficeMaterials): OfficeRefs {
  const group = new THREE.Group();
  const underlay = new THREE.Mesh(new THREE.PlaneGeometry(26.4, 19.4), materials.floor);
  underlay.rotation.x = -Math.PI / 2;
  underlay.position.set(0, 0, -0.9);
  underlay.receiveShadow = true;
  group.add(underlay);

  // Open front terrace and distant garden backdrop so the 360 orbit never
  // looks out into empty space.
  const terrace = new THREE.Mesh(
    new THREE.PlaneGeometry(46, 12),
    new THREE.MeshStandardMaterial({ color: 0x7d786e, roughness: 0.92, metalness: 0.04 }),
  );
  terrace.rotation.x = -Math.PI / 2;
  terrace.position.set(0, -0.006, 15);
  terrace.receiveShadow = true;
  group.add(terrace);
  box(group, materials.metal, 26.6, 0.028, 0.1, 0, 0.014, 8.88);
  const frontBackdrop = new THREE.Mesh(
    new THREE.PlaneGeometry(52, 24),
    new THREE.MeshBasicMaterial({ map: makeOutdoorTexture(), color: 0xd2d9cd, toneMapped: false }),
  );
  frontBackdrop.position.set(0, 6, 19.5);
  frontBackdrop.rotation.y = Math.PI;
  group.add(frontBackdrop);

  // Architecture ------------------------------------------------------------
  box(group, materials.wall, 26.4, 3.7, 0.22, 0, 1.85, -10.2);
  box(group, materials.wall, 0.22, 3.7, 19.4, -13.2, 1.85, -0.85);
  box(group, materials.wall, 0.22, 3.7, 16.2, 13.2, 1.85, -2);
  box(group, materials.metal, 26.3, 0.12, 0.05, 0, 0.06, -10.06);
  box(group, materials.metal, 0.05, 0.12, 19.3, -13.06, 0.06, -0.85);

  // Warm cove light at the top of the rear wall.
  box(group, materials.warmGlow, 26.2, 0.028, 0.02, 0, 3.52, -10.09);


  // Dark logo feature wall with a slim wood frame
  box(group, materials.featureWall, 4.7, 2.65, 0.1, -0.9, 1.72, -10.02);
  box(group, materials.woodDark, 4.9, 2.85, 0.06, -0.9, 1.72, -10.08);
  for (let i = 0; i < 7; i += 1) {
    box(group, i % 2 === 0 ? materials.woodDark : materials.wood, 0.09, 2.95, 0.08, -3.26 - i * 0.13, 1.62, -9.94);
    box(group, i % 2 === 0 ? materials.woodDark : materials.wood, 0.09, 2.95, 0.08, 1.46 + i * 0.13, 1.62, -9.94);
  }
  box(group, materials.green, 4.7, 0.035, 0.06, -0.9, 0.42, -9.95);
  const logo = new THREE.Mesh(
    new THREE.PlaneGeometry(3.55, 1.78),
    new THREE.MeshBasicMaterial({ map: makeWallLogoTexture(), transparent: true, toneMapped: false }),
  );
  logo.position.set(-0.9, 2.05, -9.925);
  group.add(logo);
  const logoLight = new THREE.PointLight(0x55f2a4, 2.2, 5, 2);
  logoLight.position.set(-0.9, 2.15, -9.2);
  group.add(logoLight);

  // CEO glass office
  addGlassWall(group, materials, "x", -4.48, -9.65, -4.05, 2.9, [-6.05, -5.05]);
  addGlassWall(group, materials, "z", -9.65, -10.0, -4.48, 2.9);
  // glass door, slightly open
  const ceoDoor = new THREE.Group();
  box(ceoDoor, materials.glass, 1.0, 2.72, 0.025, 0, 1.36, 0, 0, false);
  box(ceoDoor, materials.metal, 1.04, 0.045, 0.05, 0, 2.76, 0);
  box(ceoDoor, materials.metal, 1.04, 0.045, 0.05, 0, 0.03, 0);
  box(ceoDoor, materials.metal, 0.045, 2.72, 0.05, 0.5, 1.36, 0);
  box(ceoDoor, materials.metal, 0.045, 2.72, 0.05, -0.5, 1.36, 0);
  box(ceoDoor, materials.metal, 0.02, 0.5, 0.02, 0.38, 1.1, 0.05);
  ceoDoor.position.set(-6.05, 0, -4.42);
  ceoDoor.rotation.y = -0.42;
  group.add(ceoDoor);
  // outdoor backdrop behind the glass side
  const outdoorMaterial = new THREE.MeshBasicMaterial({ map: makeOutdoorTexture(), toneMapped: false });
  plane(group, outdoorMaterial, 5.6, 3.1, -10.0, 1.6, -7.1, Math.PI / 2);
  box(group, materials.metal, 0.08, 3.15, 5.65, -10.15, 1.6, -7.1);
  // CEO desk and credenza
  box(group, materials.wood, 2.5, 0.085, 1.05, -6.65, 0.75, -6.95);
  box(group, materials.woodDark, 2.38, 0.04, 0.95, -6.65, 0.7, -6.95);
  for (const side of [-1, 1]) {
    box(group, materials.metal, 0.07, 0.72, 0.88, -6.65 + side * 1.12, 0.36, -6.95);
  }
  box(group, materials.woodDark, 2.0, 0.4, 0.05, -6.65, 0.46, -6.53);
  box(group, materials.featureWall, 4.1, 2.45, 0.08, -6.65, 1.9, -10.0);
  box(group, materials.woodDark, 2.4, 0.72, 0.5, -6.65, 0.38, -9.55);
  box(group, materials.metal, 2.3, 0.02, 0.46, -6.65, 0.76, -9.55);
  addArt(group, materials, -6.65, 1.95, -9.83, 1.15, 0.8, 4);
  const officeLight = new THREE.PointLight(0xffd9a0, 1.6, 5, 2);
  officeLight.position.set(-6.65, 2.6, -7.6);
  group.add(officeLight);
  cylinder(group, materials.black, 0.05, 0.05, 0.09, -7.7, 0.84, -6.9);
  cylinder(group, materials.paper, 0.3, 0.3, 0.012, -7.7, 0.845, -6.9);
  box(group, materials.paper, 0.38, 0.012, 0.28, -5.8, 0.8, -6.8, -0.16);
  box(group, materials.black, 0.32, 0.02, 0.22, -5.55, 0.81, -6.95, 0.1);
  const laptop = new THREE.Group();
  box(laptop, materials.brushedMetal, 0.36, 0.015, 0.25, 0, 0.01, 0);
  const lid = new THREE.Group();
  box(lid, materials.brushedMetal, 0.36, 0.24, 0.012, 0, 0.12, 0);
  plane(lid, screenMaterial("dashboard"), 0.32, 0.2, 0, 0.12, 0.008);
  lid.position.set(0, 0.02, -0.11);
  lid.rotation.x = -0.22;
  laptop.add(lid);
  laptop.position.set(-5.9, 0.8, -7.15);
  laptop.rotation.y = 0.22;
  group.add(laptop);
  const ceoChair = makeOfficeChair(materials, true);
  ceoChair.position.set(-6.65, 0, -8.03);
  ceoChair.rotation.y = Math.PI;
  group.add(ceoChair);
  for (const x of [-7.35, -5.95]) {
    const guest = makeOfficeChair(materials, false);
    guest.position.set(x, 0, -5.65);
    guest.rotation.y = 0;
    group.add(guest);
  }
  // Coffee niche
  box(group, materials.woodDark, 3.55, 3.35, 0.14, 4.35, 1.67, -10.0);
  for (const y of [1.28, 1.94, 2.6]) {
    box(group, materials.wood, 3.3, 0.055, 0.34, 4.35, y, -9.82);
    box(group, materials.warmGlow, 3.05, 0.012, 0.02, 4.35, y - 0.03, -9.65, 0, false);
  }
  const coffeeSign = new THREE.Mesh(
    new THREE.PlaneGeometry(1.7, 0.85),
    new THREE.MeshBasicMaterial({ map: makeCoffeeSignTexture(), transparent: true, toneMapped: false }),
  );
  coffeeSign.position.set(4.35, 3.02, -9.85);
  group.add(coffeeSign);
  box(group, materials.wood, 3.55, 0.09, 0.66, 4.35, 0.98, -9.72);
  box(group, materials.woodDark, 3.55, 0.9, 0.58, 4.35, 0.48, -9.74);
  const machine = makeCoffeeMachine(materials);
  machine.position.set(4.35, 1.02, -9.73);
  group.add(machine);
  for (let i = 0; i < 3; i += 1) {
    cylinder(group, materials.ceramic, 0.04, 0.035, 0.1, 3.3 + i * 0.16, 1.07, -9.66);
  }
  for (let i = 0; i < 4; i += 1) {
    cylinder(group, materials.ceramic, 0.045, 0.04, 0.11, 5.2 + (i % 2) * 0.13, 1.04 + Math.floor(i / 2) * 0.12, -9.68);
  }
  for (let i = 0; i < 5; i += 1) {
    cylinder(group, materials.brushedMetal, 0.03, 0.03, 0.16, 3.5 + i * 0.15, 2.03, -9.82);
  }
  for (let i = 0; i < 3; i += 1) {
    const jar = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.08, 0.18, 12), materials.ceramic);
    jar.position.set(5.35 - i * 0.22, 2.1, -9.82);
    jar.castShadow = true;
    group.add(jar);
  }
  for (let i = 0; i < 3; i += 1) addPendant(group, materials, 3.45 + i * 0.9, -9.05, 0.75, 0.13);
  const coffeeLight = new THREE.PointLight(0xffc98a, 2.2, 5.5, 2);
  coffeeLight.position.set(4.35, 2.35, -8.75);
  group.add(coffeeLight);

  // Meeting room
  addGlassWall(group, materials, "x", -4.02, 5.85, 12.95, 2.85, [6.25, 7.45]);
  addGlassWall(group, materials, "z", 5.85, -10.0, -4.02, 2.85);
  const meetingDoor = new THREE.Group();
  box(meetingDoor, materials.glass, 1.22, 2.7, 0.025, 0, 1.35, 0, 0, false);
  box(meetingDoor, materials.metal, 1.26, 0.045, 0.05, 0, 2.72, 0);
  box(meetingDoor, materials.metal, 1.26, 0.045, 0.05, 0, 0.03, 0);
  box(meetingDoor, materials.metal, 0.045, 2.7, 0.05, -0.61, 1.35, 0);
  box(meetingDoor, materials.metal, 0.045, 2.7, 0.05, 0.61, 1.35, 0);
  meetingDoor.position.set(7.45, 0, -4.05);
  meetingDoor.rotation.y = -0.32;
  group.add(meetingDoor);
  const table = new THREE.Group();
  rounded(table, materials.wood, 3.8, 0.08, 1.12, 0.04, 0, 0.76, 0);
  box(table, materials.metal, 0.08, 0.7, 1.0, -1.45, 0.37, 0);
  box(table, materials.metal, 0.08, 0.7, 1.0, 1.45, 0.37, 0);
  box(table, materials.woodDark, 2.7, 0.32, 0.08, 0, 0.5, 0);
  table.position.set(9.2, 0, -7.0);
  group.add(table);
  for (let i = 0; i < 6; i += 1) {
    const chair = makeOfficeChair(materials, false);
    const side = i < 3 ? 1 : -1;
    const index = i % 3;
    chair.position.set(7.85 + index * 1.35, 0, -7.0 + side * 1.0);
    chair.rotation.y = side > 0 ? 0 : Math.PI;
    group.add(chair);
  }
  const tv = makeShowcaseTexture();
  const tvMaterial = new THREE.MeshBasicMaterial({ map: tv.texture, toneMapped: false });
  box(group, materials.black, 2.9, 1.66, 0.08, 9.2, 1.95, -9.92);
  const tvScreen = plane(group, tvMaterial, 2.7, 1.48, 9.2, 1.95, -9.87);
  tvScreen.name = "showcase-tv";
  tvScreen.userData.showcase = true;
  box(group, materials.black, 0.08, 0.45, 0.08, 9.2, 1.0, -9.9);
  box(group, materials.wood, 3.6, 0.04, 0.35, 9.2, 0.78, -9.94);
  box(group, materials.metal, 3.3, 0.012, 0.02, 9.2, 0.81, -9.78, 0, false);
  for (const x of [7.9, 8.6, 9.8, 10.5]) {
    cylinder(group, materials.ceramic, 0.035, 0.03, 0.08, x, 0.82, -7.0);
  }
  box(group, materials.paper, 0.4, 0.008, 0.28, 9.7, 0.805, -7.0, 0.1);

  // Main workstations
  const assistant = makeWorkstation(materials, {
    x: -2.6,
    z: -1.8,
    facing: Math.PI,
    dual: true,
    kinds: ["terminal", "dashboard"],
    executiveChair: false,
  });
  group.add(assistant.group);
  const cto = makeWorkstation(materials, {
    x: 2.1,
    z: -2.35,
    facing: Math.PI,
    dual: true,
    kinds: ["code", "dashboard"],
    executiveChair: true,
  });
  group.add(cto.group);
  const developer = makeWorkstation(materials, {
    x: -1.7,
    z: 2.55,
    facing: 0,
    dual: true,
    kinds: ["code", "terminal"],
    executiveChair: false,
  });
  group.add(developer.group);
  const qa = makeWorkstation(materials, {
    x: 2.75,
    z: 2.65,
    facing: 0,
    dual: true,
    kinds: ["qa", "code"],
    executiveChair: false,
  });
  group.add(qa.group);

  const devLight = new THREE.PointLight(0x5fb8ff, 0.75, 4, 2);
  devLight.position.set(-1.7, 1.3, 2.4);
  group.add(devLight);
  const qaLight = new THREE.PointLight(0x83ffc0, 0.6, 4, 2);
  qaLight.position.set(2.75, 1.3, 2.5);
  group.add(qaLight);

  // Lounge
  const rug = new THREE.Mesh(new THREE.PlaneGeometry(4.9, 3.9), new THREE.MeshStandardMaterial({ map: makeRugTexture(), roughness: 1 }));
  rug.rotation.x = -Math.PI / 2;
  rug.position.set(8.95, 0.012, 1.55);
  rug.receiveShadow = true;
  group.add(rug);
  const sofaA = makeSofa(materials, 2.9);
  place(sofaA, 11.35, 0, 1.5, -Math.PI / 2);
  group.add(sofaA);
  const sofaB = makeSofa(materials, 2.3);
  place(sofaB, 8.55, 0, 3.65, Math.PI);
  group.add(sofaB);
  const loungeChair = makeSofa(materials, 1.3);
  place(loungeChair, 6.95, 0, 0.75, -Math.PI / 3.2);
  group.add(loungeChair);
  const coffeeTable = new THREE.Group();
  cylinder(coffeeTable, materials.wood, 0.72, 0.72, 0.07, 0, 0.41, 0, 30);
  cylinder(coffeeTable, materials.metal, 0.06, 0.09, 0.38, 0, 0.19, 0, 16);
  cylinder(coffeeTable, materials.metal, 0.34, 0.38, 0.025, 0, 0.035, 0, 24);
  cylinder(coffeeTable, materials.paper, 0.14, 0.14, 0.012, -0.18, 0.45, 0.1);
  cylinder(coffeeTable, materials.ceramic, 0.055, 0.05, 0.08, 0.2, 0.47, -0.1);
  box(coffeeTable, materials.paper, 0.34, 0.035, 0.24, 0.1, 0.46, 0.26, 0.12);
  coffeeTable.position.set(8.95, 0, 1.45);
  group.add(coffeeTable);
  const floorLamp = new THREE.Group();
  cylinder(floorLamp, materials.metal, 0.16, 0.19, 0.03, 0, 0.015, 0, 20);
  cylinder(floorLamp, materials.metal, 0.018, 0.018, 1.55, 0, 0.78, 0, 8);
  const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.3, 0.3, 20, 1, true), materials.lamp);
  shade.position.y = 1.58;
  shade.castShadow = true;
  floorLamp.add(shade);
  floorLamp.position.set(10.8, 0, 3.8);
  group.add(floorLamp);
  const loungeLight = new THREE.PointLight(0xffd7a2, 1.2, 5, 2);
  loungeLight.position.set(9.6, 1.9, 1.8);
  group.add(loungeLight);

  // Plants
  const plantPositions: Array<[number, number, number, number]> = [
    [-9.0, -4.8, 1.9, 0.34],
    [-3.1, -4.9, 1.55, 0.3],
    [1.9, -9.0, 1.5, 0.27],
    [5.6, -9.2, 1.75, 0.3],
    [6.05, -4.35, 1.4, 0.24],
    [4.2, -8.95, 1.6, 0.3],
    [12.3, -3.5, 1.7, 0.3],
    [12.55, 0.2, 1.8, 0.32],
    [5.8, 2.4, 1.5, 0.27],
    [-7.1, 0.55, 1.6, 0.29],
    [-4.9, 4.9, 1.35, 0.25],
    [4.4, 4.9, 1.45, 0.27],
    [11.6, 4.6, 1.5, 0.27],
  ];
  for (const [x, z, height, radius] of plantPositions) {
    const plant = makePlant(materials, height, radius);
    plant.position.set(x, 0, z);
    group.add(plant);
  }

  // Desk plants
  for (const [x, z] of [
    [-5.0, -2.1],
    [1.55, -2.6],
    [4.2, 2.3],
  ]) {
    const plant = makePlant(materials, 0.55, 0.12);
    plant.position.set(x, 0.78, z);
    group.add(plant);
  }

  // Wall details
  addArt(group, materials, 7.1, 2.2, -9.86, 0.95, 0.7, 1);
  addArt(group, materials, 2.2, 1.95, -9.86, 0.8, 1.0, 2);
  addArt(group, materials, 12.9, 2.0, -1.4, 1.1, 0.8, 3, -Math.PI / 2);
  // wall clock
  const clock = new THREE.Group();
  cylinder(clock, materials.black, 0.28, 0.28, 0.04, 0, 0, 0, 32);
  cylinder(clock, materials.ceramic, 0.25, 0.25, 0.045, 0, 0, 0.008, 32);
  box(clock, materials.black, 0.018, 0.16, 0.01, 0, 0.06, 0.033);
  box(clock, materials.black, 0.1, 0.016, 0.01, 0.04, -0.02, 0.034, 0.6);
  clock.rotation.x = Math.PI / 2;
  clock.position.set(6.55, 2.55, -9.88);
  group.add(clock);

  // Directory sign near entrance
  const signGroup = new THREE.Group();
  box(signGroup, materials.woodDark, 1.1, 0.5, 0.06, 0, 0, 0);
  box(signGroup, materials.green, 0.9, 0.02, 0.02, 0, 0.1, 0.04, 0, false);
  signGroup.position.set(5.2, 1.75, -4.02);
  group.add(signGroup);

  const seats: Record<string, SeatAnchor> = {
    "ceo-assistant": assistant.seat,
    cto: cto.seat,
    developer: developer.seat,
    "qa-engineer": qa.seat,
  };

  const meetingSeats: SeatAnchor[] = [
    { position: new THREE.Vector3(7.85, 0, -6.0), facing: Math.PI },
    { position: new THREE.Vector3(9.2, 0, -6.0), facing: Math.PI },
    { position: new THREE.Vector3(10.55, 0, -6.0), facing: Math.PI },
    { position: new THREE.Vector3(7.85, 0, -8.0), facing: 0 },
    { position: new THREE.Vector3(9.2, 0, -8.0), facing: 0 },
    { position: new THREE.Vector3(10.55, 0, -8.0), facing: 0 },
  ];

  const focusPoints: Record<string, THREE.Vector3> = {
    owner: new THREE.Vector3(-6.65, 1.3, -7.4),
    "ceo-assistant": new THREE.Vector3(-3.8, 1.1, -2.2),
    cto: new THREE.Vector3(2.75, 1.1, -2.7),
    developer: new THREE.Vector3(-3.8, 1.1, 3.0),
    "qa-engineer": new THREE.Vector3(2.75, 1.1, 3.1),
    meeting: new THREE.Vector3(9.2, 1.0, -7.0),
    coffee: new THREE.Vector3(4.35, 1.2, -8.5),
    lounge: new THREE.Vector3(8.95, 0.8, 1.5),
  };

  return {
    group,
    coffeeSpots: [
      { position: new THREE.Vector3(3.55, 0, -8.18), facing: Math.PI },
      { position: new THREE.Vector3(5.15, 0, -8.18), facing: Math.PI },
      { position: new THREE.Vector3(3.55, 0, -9.25), facing: Math.PI },
      { position: new THREE.Vector3(5.15, 0, -9.25), facing: Math.PI },
    ],
    meetingSeats,
    ownerSeat: { position: new THREE.Vector3(-6.65, 0, -8.03), facing: 0 },
    seats,
    focusPoints,
    dynamicWorkstations: new Map(),
    materials,
    tvScreen,
    tvUpdate: tv.update,
  };
}

export function addDynamicWorkstation(refs: OfficeRefs, employeeId: string, x: number, z: number, facing: number, privateOffice = false): void {
  if (refs.dynamicWorkstations.has(employeeId)) return;
  if (privateOffice) {
    const enclosure = new THREE.Group();
    enclosure.name = `private-office-${employeeId}`;
    addGlassWall(enclosure, refs.materials, "x", -1.9, -1.6, 1.6, 2.7);
    addGlassWall(enclosure, refs.materials, "x", 1.9, -1.6, 1.6, 2.7);
    addGlassWall(enclosure, refs.materials, "z", -1.6, -1.9, 1.9, 2.7);
    addGlassWall(enclosure, refs.materials, "z", 1.6, -1.9, 0.35, 2.7);
    rounded(enclosure, refs.materials.rug, 3.5, 0.025, 2.8, 0.12, 0, 0.02, 0);
    const light = new THREE.PointLight(0xffd39a, 1.1, 5, 2);
    light.position.set(0, 2.5, 0);
    enclosure.add(light);
    enclosure.position.set(x, 0, z);
    refs.group.add(enclosure);
  }
  const workstation = makeWorkstation(refs.materials, {
    x,
    z,
    facing,
    dual: false,
    kinds: ["dashboard"],
  });
  workstation.group.name = `dynamic-workstation-${employeeId}`;
  refs.group.add(workstation.group);
  refs.dynamicWorkstations.set(employeeId, workstation.group);
  refs.seats[employeeId] = workstation.seat;
  refs.focusPoints[employeeId] = new THREE.Vector3(x, 1.1, z);
}
