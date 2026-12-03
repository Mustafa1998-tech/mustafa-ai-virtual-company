import * as THREE from "three";
import { GLTFLoader, type GLTF } from "three/addons/loaders/GLTFLoader.js";
import { clone as cloneSkeleton } from "three/addons/utils/SkeletonUtils.js";

export type AvatarMode =
  | "idle"
  | "idleSit"
  | "walking"
  | "thinking"
  | "typing"
  | "talking"
  | "meeting"
  | "coffee"
  | "celebrate"
  | "offline";

const MODEL_URLS: Record<string, string> = {
  businesswoman: "/characters/businesswoman-rigged-1k.glb",
  businessman: "/characters/businessman-rigged-1k.glb",
  man: "/characters/man-rigged-1k.glb",
  woman: "/characters/woman-rigged-1k.glb",
};

export const AVATAR_HEIGHT: Record<string, number> = {
  businesswoman: 1.7,
  businessman: 1.8,
  man: 1.8,
  woman: 1.7,
};

let loader: GLTFLoader | null = null;
const sourceCache = new Map<string, Promise<GLTF>>();

export function loadAvatarSource(key: string): Promise<GLTF> {
  if (!loader) loader = new GLTFLoader();
  if (!sourceCache.has(key)) {
    const url = MODEL_URLS[key] ?? MODEL_URLS.man;
    sourceCache.set(
      key,
      new Promise((resolve, reject) => {
        loader!.load(url, resolve, undefined, reject);
      }),
    );
  }
  return sourceCache.get(key)!;
}

const BONE_NAMES = [
  "Hips",
  "Spine02",
  "Spine01",
  "Spine",
  "neck",
  "Head",
  "head_end",
  "LeftShoulder",
  "LeftArm",
  "LeftForeArm",
  "LeftHand",
  "RightShoulder",
  "RightArm",
  "RightForeArm",
  "RightHand",
  "LeftUpLeg",
  "LeftLeg",
  "LeftFoot",
  "LeftToeBase",
  "RightUpLeg",
  "RightLeg",
  "RightFoot",
  "RightToeBase",
];

const CHILD: Record<string, string> = {
  Spine02: "Spine01",
  Spine01: "Spine",
  Spine: "neck",
  neck: "Head",
  Head: "head_end",
  LeftArm: "LeftForeArm",
  LeftForeArm: "LeftHand",
  RightArm: "RightForeArm",
  RightForeArm: "RightHand",
  LeftUpLeg: "LeftLeg",
  LeftLeg: "LeftFoot",
  LeftFoot: "LeftToeBase",
  RightUpLeg: "RightLeg",
  RightLeg: "RightFoot",
  RightFoot: "RightToeBase",
};

const SIT_DROP = -0.42;

function shortestAngle(from: number, to: number): number {
  let delta = (to - from) % (Math.PI * 2);
  if (delta > Math.PI) delta -= Math.PI * 2;
  if (delta < -Math.PI) delta += Math.PI * 2;
  return delta;
}

export class HumanAvatar {
  readonly container = new THREE.Group();
  readonly modelRoot = new THREE.Group();
  private mixer: THREE.AnimationMixer | null = null;
  private walkAction: THREE.AnimationAction | null = null;
  private bones = new Map<string, THREE.Bone>();
  private rest = new Map<string, THREE.Quaternion>();
  private mode: AvatarMode = "idle";
  private elapsed = 0;
  private facing = 0;
  private targetFacing = 0;
  private readonly ring: THREE.Mesh;
  private readonly tmpA = new THREE.Vector3();
  private readonly tmpB = new THREE.Vector3();
  private readonly tmpQ = new THREE.Quaternion();
  private readonly tmpQ2 = new THREE.Quaternion();
  private readonly tmpQ3 = new THREE.Quaternion();
  private seated = false;
  private readonly baseHeight: number;

  constructor(source: GLTF, key: string, tint?: number) {
    this.baseHeight = AVATAR_HEIGHT[key] ?? 1.75;
    const clone = cloneSkeleton(source.scene) as THREE.Group;
    clone.traverse((object) => {
      if ((object as THREE.Bone).isBone) {
        const bone = object as THREE.Bone;
        if (BONE_NAMES.includes(bone.name)) this.bones.set(bone.name, bone);
      }
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.frustumCulled = false;
        const material = mesh.material as THREE.MeshStandardMaterial;
        if (material && material.isMeshStandardMaterial) {
          const prepared = material.clone();
          prepared.envMapIntensity = 0.7;
          prepared.roughness = Math.max(0.42, prepared.roughness ?? 0.6);
          if (tint) prepared.color.lerp(new THREE.Color(tint), 0.16);
          mesh.material = prepared;
        }
      }
    });
    for (const [name, bone] of this.bones) this.rest.set(name, bone.quaternion.clone());
    this.modelRoot.add(clone);
    this.container.add(this.modelRoot);

    this.mixer = new THREE.AnimationMixer(clone);
    const walkClip = source.animations.find((clip) => clip.name.toLowerCase().includes("walk"));
    if (walkClip) {
      this.walkAction = this.mixer.clipAction(walkClip);
      this.walkAction.setLoop(THREE.LoopRepeat, Infinity);
    }

    const ringGeometry = new THREE.RingGeometry(0.34, 0.44, 48);
    const ringMaterial = new THREE.MeshBasicMaterial({
      color: 0x38d483,
      transparent: true,
      opacity: 0.85,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.ring = new THREE.Mesh(ringGeometry, ringMaterial);
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.position.y = 0.018;
    this.ring.visible = false;
    this.container.add(this.ring);
  }

  get height(): number {
    return this.baseHeight;
  }

  get currentMode(): AvatarMode {
    return this.mode;
  }

  setVisible(visible: boolean): void {
    this.modelRoot.visible = visible;
  }

  setSelected(selected: boolean): void {
    this.ring.visible = selected;
  }

  setPosition(x: number, z: number, y = 0): void {
    this.container.position.set(x, y, z);
  }

  moveTo(x: number, z: number, dt: number, speed = 1.35): boolean {
    const dx = x - this.container.position.x;
    const dz = z - this.container.position.z;
    const distance = Math.hypot(dx, dz);
    if (distance < 0.04) {
      this.container.position.x = x;
      this.container.position.z = z;
      return true;
    }
    const step = Math.min(distance, speed * dt);
    this.container.position.x += (dx / distance) * step;
    this.container.position.z += (dz / distance) * step;
    this.faceTowards(Math.atan2(dx, dz), dt);
    return false;
  }

  faceTowards(angle: number, dt: number): void {
    this.targetFacing = angle;
    const delta = shortestAngle(this.facing, angle);
    this.facing += delta * Math.min(1, dt * 9);
    this.container.rotation.y = this.facing;
  }

  snapFacing(angle: number): void {
    this.facing = angle;
    this.targetFacing = angle;
    this.container.rotation.y = angle;
  }

  setMode(mode: AvatarMode): void {
    if (this.mode === mode) return;
    this.mode = mode;
    if (mode === "walking") {
      this.mixer?.stopAllAction();
      if (this.walkAction) {
        this.walkAction.reset();
        this.walkAction.enabled = true;
        this.walkAction.setEffectiveWeight(1);
        this.walkAction.play();
      }
      this.seated = false;
      this.modelRoot.position.y = 0;
      return;
    }
    this.mixer?.stopAllAction();
    this.seated = mode === "idleSit" || mode === "typing" || mode === "thinking" || mode === "talking" || mode === "meeting";
    this.modelRoot.position.y = this.seated ? SIT_DROP : 0;
    this.resetPose();
    this.applyPose(0);
  }

  update(dt: number): void {
    this.elapsed += dt;
    if (this.mode === "walking") {
      this.mixer?.update(dt);
      return;
    }
    const delta = shortestAngle(this.facing, this.targetFacing);
    if (Math.abs(delta) > 0.001 && this.mode !== "typing" && this.mode !== "meeting") {
      this.facing += delta * Math.min(1, dt * 7);
      this.container.rotation.y = this.facing;
    }
    this.resetPose();
    this.applyPose(this.elapsed);
  }

  headPosition(target: THREE.Vector3): THREE.Vector3 {
    const head = this.bones.get("Head");
    if (!head) return target.copy(this.container.position).add(new THREE.Vector3(0, this.baseHeight + 0.1, 0));
    head.getWorldPosition(target);
    target.y += 0.28;
    return target;
  }

  worldPosition(target: THREE.Vector3): THREE.Vector3 {
    return target.copy(this.container.position);
  }

  private resetPose(): void {
    for (const [name, quaternion] of this.rest) {
      const bone = this.bones.get(name);
      if (bone) bone.quaternion.copy(quaternion);
    }
    this.modelRoot.position.y = this.seated ? SIT_DROP : 0;
    this.modelRoot.updateMatrixWorld(true);
  }

  private aim(name: string, localDirection: THREE.Vector3): void {
    const bone = this.bones.get(name);
    const childName = CHILD[name];
    const child = childName ? this.bones.get(childName) : null;
    if (!bone || !child || !bone.parent) return;
    this.modelRoot.updateMatrixWorld(true);
    bone.getWorldPosition(this.tmpA);
    child.getWorldPosition(this.tmpB);
    const current = this.tmpB.sub(this.tmpA).normalize();
    const target = localDirection
      .clone()
      .normalize()
      .applyQuaternion(this.container.getWorldQuaternion(this.tmpQ));
    if (current.dot(target) > 0.99995) return;
    const worldDelta = new THREE.Quaternion().setFromUnitVectors(current, target);
    const parentWorld = bone.parent.getWorldQuaternion(this.tmpQ2);
    const localDelta = this.tmpQ3.copy(parentWorld).invert().multiply(worldDelta).multiply(parentWorld);
    bone.quaternion.premultiply(localDelta);
    bone.updateMatrixWorld(true);
  }

  private applySeatedTorso(time: number, lean = 0.06): void {
    const breath = Math.sin(time * 1.15) * 0.012;
    this.aim("Spine02", new THREE.Vector3(0, 1, lean));
    this.aim("Spine01", new THREE.Vector3(0, 1, lean + breath));
    this.aim("Spine", new THREE.Vector3(0, 1, lean + 0.02 + breath));
    this.aim("neck", new THREE.Vector3(0, 1, 0.035));
  }

  private applyLegs(sitting: boolean): void {
    if (!sitting) {
      this.aim("LeftUpLeg", new THREE.Vector3(-0.02, -1, 0.03));
      this.aim("RightUpLeg", new THREE.Vector3(0.02, -1, 0.03));
      return;
    }
    this.aim("LeftUpLeg", new THREE.Vector3(-0.06, -0.05, 1));
    this.aim("LeftLeg", new THREE.Vector3(0.01, -1, 0.06));
    this.aim("LeftFoot", new THREE.Vector3(0, -0.18, 1));
    this.aim("RightUpLeg", new THREE.Vector3(0.06, -0.05, 1));
    this.aim("RightLeg", new THREE.Vector3(-0.01, -1, 0.06));
    this.aim("RightFoot", new THREE.Vector3(0, -0.18, 1));
  }

  private applyStandingArms(time: number): void {
    const sway = Math.sin(time * 0.9) * 0.02;
    this.aim("LeftArm", new THREE.Vector3(-0.13, -1, 0.02 + sway));
    this.aim("LeftForeArm", new THREE.Vector3(-0.08, -1, 0.12));
    this.aim("RightArm", new THREE.Vector3(0.13, -1, 0.02 - sway));
    this.aim("RightForeArm", new THREE.Vector3(0.08, -1, 0.12));
  }

  private applyDeskArms(time: number, typing: boolean): void {
    if (typing) {
      const left = Math.sin(time * 9.4) * 0.035;
      const right = Math.sin(time * 9.4 + Math.PI) * 0.035;
      this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.1));
      this.aim("LeftForeArm", new THREE.Vector3(-0.14, -0.28 + left, 1));
      this.aim("RightArm", new THREE.Vector3(0.16, -1, 0.1));
      this.aim("RightForeArm", new THREE.Vector3(0.14, -0.28 + right, 1));
      this.aim("Head", new THREE.Vector3(0, 0.95, 0.28));
    } else {
      this.aim("LeftArm", new THREE.Vector3(-0.2, -1, 0.06));
      this.aim("LeftForeArm", new THREE.Vector3(-0.18, -0.62, 0.82));
      this.aim("RightArm", new THREE.Vector3(0.2, -1, 0.06));
      this.aim("RightForeArm", new THREE.Vector3(0.18, -0.62, 0.82));
      this.aim("Head", new THREE.Vector3(0, 1, 0.12));
    }
  }

  private applyPose(time: number): void {
    switch (this.mode) {
      case "idleSit":
        this.applySeatedTorso(time, 0.05);
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.4) * 0.12, 1, 0.13));
        this.applyLegs(true);
        this.applyDeskArms(time, false);
        break;
      case "typing":
        this.applySeatedTorso(time, 0.09);
        this.applyLegs(true);
        this.applyDeskArms(time, true);
        break;
      case "thinking":
        this.applySeatedTorso(time, 0.08);
        this.aim("Head", new THREE.Vector3(0.16, 0.94, 0.3));
        this.applyLegs(true);
        this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.12));
        this.aim("LeftForeArm", new THREE.Vector3(-0.12, -0.5, 0.9));
        this.aim("RightArm", new THREE.Vector3(0.16, -0.9, 0.34));
        this.aim("RightForeArm", new THREE.Vector3(-0.15, 0.75, 0.5));
        break;
      case "talking":
        this.applySeatedTorso(time, 0.05);
        this.applyLegs(true);
        this.aim("LeftArm", new THREE.Vector3(-0.2, -1, 0.06));
        this.aim("LeftForeArm", new THREE.Vector3(-0.18, -0.55, 0.84));
        this.aim("RightArm", new THREE.Vector3(0.36, -0.75, 0.42 + Math.sin(time * 2.2) * 0.08));
        this.aim("RightForeArm", new THREE.Vector3(-0.2, 0.55, 0.8));
        this.aim("Head", new THREE.Vector3(Math.sin(time * 1.4) * 0.18, 1, 0.12));
        break;
      case "meeting":
        this.applySeatedTorso(time, 0.04);
        this.applyLegs(true);
        this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.1));
        this.aim("LeftForeArm", new THREE.Vector3(-0.16, -0.45, 0.9));
        this.aim("RightArm", new THREE.Vector3(0.16, -1, 0.1));
        this.aim("RightForeArm", new THREE.Vector3(0.16, -0.45, 0.9));
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.55) * 0.3, 1, 0.1));
        break;
      case "coffee":
        this.applySeatedTorso(time, 0.06);
        this.aim("Head", new THREE.Vector3(0, 0.96, 0.24));
        this.aim("LeftArm", new THREE.Vector3(-0.14, -1, 0.02));
        this.aim("LeftForeArm", new THREE.Vector3(-0.08, -1, 0.12));
        this.aim("RightArm", new THREE.Vector3(0.2, -0.72, 0.54));
        this.aim("RightForeArm", new THREE.Vector3(-0.08, 0.15, 1));
        this.applyLegs(false);
        break;
      case "celebrate":
        this.applySeatedTorso(time, 0);
        this.aim("Head", new THREE.Vector3(0, 1, -0.06));
        this.aim("LeftArm", new THREE.Vector3(-0.55, 1, 0.16));
        this.aim("LeftForeArm", new THREE.Vector3(-0.25, 1, 0.15));
        this.aim("RightArm", new THREE.Vector3(0.55, 1, 0.16));
        this.aim("RightForeArm", new THREE.Vector3(0.25, 1, 0.15));
        this.applyLegs(false);
        break;
      case "offline":
      case "idle":
        this.applySeatedTorso(time, 0.04);
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.3) * 0.1, 1, 0.1));
        this.applyLegs(false);
        this.applyStandingArms(time);
        break;
      default:
        break;
    }
  }
}
