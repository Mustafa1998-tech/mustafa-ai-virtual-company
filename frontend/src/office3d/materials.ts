import * as THREE from "three";
import {
  makeFabricTexture,
  makeFloorTexture,
  makeMarbleTexture,
  makeWoodTexture,
} from "./textures";

export interface OfficeMaterials {
  floor: THREE.MeshStandardMaterial;
  wall: THREE.MeshStandardMaterial;
  wallWarm: THREE.MeshStandardMaterial;
  featureWall: THREE.MeshStandardMaterial;
  ceiling: THREE.MeshStandardMaterial;
  marble: THREE.MeshStandardMaterial;
  wood: THREE.MeshStandardMaterial;
  woodDark: THREE.MeshStandardMaterial;
  black: THREE.MeshStandardMaterial;
  metal: THREE.MeshStandardMaterial;
  glassFrame: THREE.MeshStandardMaterial;
  brushedMetal: THREE.MeshStandardMaterial;
  glass: THREE.MeshPhysicalMaterial;
  glassFrost: THREE.MeshPhysicalMaterial;
  fabric: THREE.MeshStandardMaterial;
  fabricLight: THREE.MeshStandardMaterial;
  leather: THREE.MeshStandardMaterial;
  green: THREE.MeshStandardMaterial;
  greenDark: THREE.MeshStandardMaterial;
  plant: THREE.MeshStandardMaterial;
  plantDark: THREE.MeshStandardMaterial;
  ceramic: THREE.MeshStandardMaterial;
  soil: THREE.MeshStandardMaterial;
  paper: THREE.MeshStandardMaterial;
  lamp: THREE.MeshStandardMaterial;
  warmGlow: THREE.MeshBasicMaterial;
  coolGlow: THREE.MeshBasicMaterial;
  screenGlass: THREE.MeshPhysicalMaterial;
  tvGlass: THREE.MeshPhysicalMaterial;
  rug: THREE.MeshStandardMaterial;
}

export function createMaterials(): OfficeMaterials {
  const floorMap = makeFloorTexture();
  floorMap.anisotropy = 16;
  const fabricMap = makeFabricTexture();
  const woodMap = makeWoodTexture("oak");
  const walnutMap = makeWoodTexture("walnut");
  const marbleMap = makeMarbleTexture();

  return {
    floor: new THREE.MeshStandardMaterial({
      map: floorMap,
      color: 0x8b847a,
      roughness: 0.27,
      metalness: 0.05,
      envMapIntensity: 1.05,
    }),
    wall: new THREE.MeshStandardMaterial({ color: 0xd4cec4, roughness: 0.94, metalness: 0.0 }),
    wallWarm: new THREE.MeshStandardMaterial({ color: 0xc4bcaf, roughness: 0.92 }),
    featureWall: new THREE.MeshStandardMaterial({ color: 0x303a39, roughness: 0.82, metalness: 0.12 }),
    ceiling: new THREE.MeshStandardMaterial({
      color: 0x8e877b,
      roughness: 0.95,
      metalness: 0.0,
      emissive: 0x3c372f,
      emissiveIntensity: 0.55,
    }),
    marble: new THREE.MeshStandardMaterial({ map: marbleMap, color: 0xffffff, roughness: 0.22, metalness: 0.02, envMapIntensity: 1.1 }),
    wood: new THREE.MeshStandardMaterial({ map: woodMap, color: 0xffffff, roughness: 0.5, metalness: 0.03 }),
    woodDark: new THREE.MeshStandardMaterial({ map: walnutMap, color: 0xffffff, roughness: 0.55, metalness: 0.02 }),
    black: new THREE.MeshStandardMaterial({ color: 0x1d2329, roughness: 0.56, metalness: 0.3 }),
    metal: new THREE.MeshStandardMaterial({ color: 0x2c3339, roughness: 0.36, metalness: 0.78 }),
    glassFrame: new THREE.MeshStandardMaterial({ color: 0x4d565c, roughness: 0.32, metalness: 0.7 }),
    brushedMetal: new THREE.MeshStandardMaterial({ color: 0x9aa1a4, roughness: 0.34, metalness: 0.86 }),
    glass: new THREE.MeshPhysicalMaterial({
      color: 0xd4e4e6,
      transparent: true,
      opacity: 0.22,
      roughness: 0.04,
      metalness: 0,
      transmission: 0,
      side: THREE.DoubleSide,
      depthWrite: false,
      envMapIntensity: 1.25,
    }),
    glassFrost: new THREE.MeshPhysicalMaterial({
      color: 0xd6dedc,
      transparent: true,
      opacity: 0.4,
      roughness: 0.55,
      metalness: 0,
      side: THREE.DoubleSide,
      depthWrite: false,
    }),
    fabric: new THREE.MeshStandardMaterial({ map: fabricMap, color: 0x9aa2a8, roughness: 0.92 }),
    fabricLight: new THREE.MeshStandardMaterial({ map: fabricMap, color: 0xd9d4c8, roughness: 0.94 }),
    leather: new THREE.MeshStandardMaterial({ color: 0x252a2f, roughness: 0.38, metalness: 0.05, envMapIntensity: 0.9 }),
    green: new THREE.MeshStandardMaterial({ color: 0x23a35b, roughness: 0.42, metalness: 0.12 }),
    greenDark: new THREE.MeshStandardMaterial({ color: 0x146c3e, roughness: 0.5, metalness: 0.1 }),
    plant: new THREE.MeshStandardMaterial({ color: 0x2e6b3c, roughness: 0.72, side: THREE.DoubleSide }),
    plantDark: new THREE.MeshStandardMaterial({ color: 0x1d4b2b, roughness: 0.75, side: THREE.DoubleSide }),
    ceramic: new THREE.MeshStandardMaterial({ color: 0xf2f0e9, roughness: 0.34, metalness: 0.02 }),
    soil: new THREE.MeshStandardMaterial({ color: 0x3b2d22, roughness: 1 }),
    paper: new THREE.MeshStandardMaterial({ color: 0xf5f1e8, roughness: 0.9 }),
    lamp: new THREE.MeshStandardMaterial({ color: 0xf6e8cd, roughness: 0.6, emissive: 0xffdf9e, emissiveIntensity: 0.35 }),
    warmGlow: new THREE.MeshBasicMaterial({ color: 0xffd59a, toneMapped: false }),
    coolGlow: new THREE.MeshBasicMaterial({ color: 0xdcefff, toneMapped: false }),
    screenGlass: new THREE.MeshPhysicalMaterial({
      color: 0x0a1420,
      roughness: 0.18,
      metalness: 0.6,
      clearcoat: 1,
      clearcoatRoughness: 0.1,
    }),
    tvGlass: new THREE.MeshPhysicalMaterial({
      color: 0x060b12,
      roughness: 0.12,
      metalness: 0.5,
      clearcoat: 1,
      clearcoatRoughness: 0.08,
    }),
    rug: new THREE.MeshStandardMaterial({ color: 0xb9b1a3, roughness: 1 }),
  };
}
