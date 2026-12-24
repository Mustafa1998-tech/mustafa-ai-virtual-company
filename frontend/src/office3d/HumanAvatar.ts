import * as THREE from "three";
import { GLTFLoader, type GLTF } from "three/addons/loaders/GLTFLoader.js";
import { clone as cloneSkeleton } from "three/addons/utils/SkeletonUtils.js";

/**
 * Visual states rendered by the office.
 *
 * Each value is produced from something that really happened in the agent
 * runtime (a tool execution, a meeting record, a failure). Nothing here is a
 * decorative loop that pretends work is happening.
 */
export type AvatarMode =
  | "idle"
  | "idleSit"
  | "walking"
  | "thinking"
  | "planning"
  | "coding"
  | "testing"
  | "reviewing"
  | "typing"
  | "talking"
  | "talkingStand"
  | "meeting"
  | "coffee"
  | "celebrate"
  | "waiting"
  | "error"
  | "handoff"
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

const SEATED_MODES: ReadonlySet<AvatarMode> = new Set<AvatarMode>([
  "idleSit",
  "typing",
  "thinking",
  "planning",
  "coding",
  "testing",
  "reviewing",
  "talking",
  "meeting",
  "waiting",
  "error",
]);

const WALKING_MODES: ReadonlySet<AvatarMode> = new Set<AvatarMode>(["walking", "handoff"]);

const SIT_DROP = -0.42;
const TRANSITION_SECONDS = 0.42;

function shortestAngle(from: number, to: number): number {
  let delta = (to - from) % (Math.PI * 2);
  if (delta > Math.PI) delta -= Math.PI * 2;
  if (delta < -Math.PI) delta += Math.PI * 2;
  return delta;
}

/** Deterministic per-avatar timing so colleagues never move in lockstep. */
export interface AvatarVariation {
  phase?: number;
  tempo?: number;
}

export class HumanAvatar {
  readonly container = new THREE.Group();
  readonly modelRoot = new THREE.Group();
  private mixer: THREE.AnimationMixer | null = null;
  private walkAction: THREE.AnimationAction | null = null;
  private readonly walkTempo: number;
  private bones = new Map<string, THREE.Bone>();
  private rest = new Map<string, THREE.Quaternion>();
  /** Rest direction from each bone to its child, in that bone's local space. */
  private restDir = new Map<string, THREE.Vector3>();
  /** Ancestors of each bone, ordered from the closest up to the model root. */
  private aimChains = new Map<string, THREE.Object3D[]>();
  private mode: AvatarMode = "idle";
  private elapsed = 0;
  private blend = 1;
  private facing = 0;
  private targetFacing = 0;
  private readonly phase: number;
  private readonly tempo: number;
  private readonly ring: THREE.Mesh;
  private readonly tmpTarget = new THREE.Vector3();
  private readonly tmpQ = new THREE.Quaternion();
  private readonly tmpQ2 = new THREE.Quaternion();
  private readonly tmpQ3 = new THREE.Quaternion();
  private seated = false;
  private readonly baseHeight: number;
  private speakLevel = 0;

  constructor(source: GLTF, key: string, tint?: number, variation: AvatarVariation = {}) {
    this.baseHeight = AVATAR_HEIGHT[key] ?? 1.75;
    this.phase = variation.phase ?? 0;
    this.tempo = variation.tempo ?? 1;
    this.walkTempo = 0.92 + (variation.tempo ?? 1) * 0.12;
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
          prepared.envMapIntensity = 0.95;
          prepared.roughness = Math.min(0.85, Math.max(0.34, prepared.roughness ?? 0.6));
          if (tint) prepared.color.lerp(new THREE.Color(tint), 0.22);
          mesh.material = prepared;
        }
      }
    });
    for (const [name, bone] of this.bones) {
      this.rest.set(name, bone.quaternion.clone());
      const childName = CHILD[name];
      const child = childName ? this.bones.get(childName) : null;
      if (child) this.restDir.set(name, child.position.clone().normalize());
    }
    this.modelRoot.add(clone);
    this.container.add(this.modelRoot);

    for (const [name, bone] of this.bones) {
      const chain: THREE.Object3D[] = [];
      let node: THREE.Object3D | null = bone.parent;
      while (node && node !== this.modelRoot) {
        chain.push(node);
        node = node.parent;
      }
      this.aimChains.set(name, chain);
    }

    this.mixer = new THREE.AnimationMixer(clone);
    const walkClip = source.animations.find((clip) => clip.name.toLowerCase().includes("walk"));
    if (walkClip) {
      this.walkAction = this.mixer.clipAction(walkClip);
      this.walkAction.setLoop(THREE.LoopRepeat, Infinity);
      this.walkAction.timeScale = this.walkTempo;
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

  get isSeated(): boolean {
    return this.seated;
  }

  setVisible(visible: boolean): void {
    this.modelRoot.visible = visible;
  }

  setSelected(selected: boolean): void {
    this.ring.visible = selected;
  }

  /** Procedural speech energy (0..1). Drives head/jaw motion while audio plays. */
  setSpeaking(level: number): void {
    this.speakLevel = Math.max(0, Math.min(1, level));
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
    // A brand-new pose eases in from the current body position instead of
    // snapping. Walking keeps its own blend from the locomotion clip.
    this.blend = WALKING_MODES.has(mode) ? 1 : 0;
    if (WALKING_MODES.has(mode)) {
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
    this.seated = SEATED_MODES.has(mode);
    this.modelRoot.position.y = this.seated ? SIT_DROP : 0;
    this.resetPose();
  }

  update(dt: number): void {
    this.elapsed += dt;
    if (WALKING_MODES.has(this.mode)) {
      this.mixer?.update(dt);
      return;
    }
    if (this.blend < 1) this.blend = Math.min(1, this.blend + dt / TRANSITION_SECONDS);
    const delta = shortestAngle(this.facing, this.targetFacing);
    if (Math.abs(delta) > 0.001 && this.mode !== "typing" && this.mode !== "meeting") {
      this.facing += delta * Math.min(1, dt * 7);
      this.container.rotation.y = this.facing;
    }
    this.resetPose();
    this.applyPose(this.poseTime());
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

  private poseTime(): number {
    return this.elapsed * this.tempo + this.phase;
  }

  private resetPose(): void {
    for (const [name, quaternion] of this.rest) {
      const bone = this.bones.get(name);
      if (bone) bone.quaternion.copy(quaternion);
    }
    this.modelRoot.position.y = this.seated ? SIT_DROP : 0;
  }

  /**
   * Point a bone at a direction expressed in the avatar's local frame.
   *
   * The target rotation is computed directly from the rest orientation of the
   * bone and the world rotation of its parent chain. That keeps the pose exact
   * while avoiding per-bone `updateMatrixWorld` calls: the previous version
   * forced a full skeleton update for every aimed bone (roughly 500 matrix
   * updates per avatar per frame), which dominated the frame budget.
   *
   * `weight` below 1 blends the target back toward the rest direction, which
   * is what produces the smooth ease-in on a state change without needing a
   * second skeleton or a separate animation clip.
   */
  private aim(name: string, localDirection: THREE.Vector3, weight = 1): void {
    const bone = this.bones.get(name);
    const dLocal = this.restDir.get(name);
    const restQuat = this.rest.get(name);
    if (!bone || !dLocal || !restQuat || !bone.parent) return;

    const chain = this.aimChains.get(name);
    const parentQ = this.tmpQ3.identity();
    if (chain) {
      for (let index = chain.length - 1; index >= 0; index -= 1) {
        parentQ.multiply(chain[index].quaternion);
      }
    }

    const target = this.tmpTarget
      .copy(localDirection)
      .normalize()
      .applyQuaternion(this.tmpQ.copy(parentQ).invert())
      .normalize();
    if (weight < 1) target.lerp(dLocal, 1 - weight).normalize();
    if (dLocal.dot(target) > 0.99995) return;
    this.tmpQ2.setFromUnitVectors(dLocal, target);
    bone.quaternion.copy(this.tmpQ2).multiply(restQuat);
  }

  private applySeatedTorso(time: number, lean = 0.06, weight = 1): void {
    const breath = Math.sin(time * 1.15) * 0.012;
    this.aim("Spine02", new THREE.Vector3(0, 1, lean), weight);
    this.aim("Spine01", new THREE.Vector3(0, 1, lean + breath), weight);
    this.aim("Spine", new THREE.Vector3(0, 1, lean + 0.02 + breath), weight);
    this.aim("neck", new THREE.Vector3(0, 1, 0.035), weight);
  }

  private applyLegs(sitting: boolean, weight = 1): void {
    if (!sitting) {
      this.aim("LeftUpLeg", new THREE.Vector3(-0.02, -1, 0.03), weight);
      this.aim("RightUpLeg", new THREE.Vector3(0.02, -1, 0.03), weight);
      return;
    }
    this.aim("LeftUpLeg", new THREE.Vector3(-0.06, -0.05, 1), weight);
    this.aim("LeftLeg", new THREE.Vector3(0.01, -1, 0.06), weight);
    this.aim("LeftFoot", new THREE.Vector3(0, -0.18, 1), weight);
    this.aim("RightUpLeg", new THREE.Vector3(0.06, -0.05, 1), weight);
    this.aim("RightLeg", new THREE.Vector3(-0.01, -1, 0.06), weight);
    this.aim("RightFoot", new THREE.Vector3(0, -0.18, 1), weight);
  }

  private applyStandingArms(time: number, weight = 1): void {
    const sway = Math.sin(time * 0.9) * 0.02;
    this.aim("LeftArm", new THREE.Vector3(-0.13, -1, 0.02 + sway), weight);
    this.aim("LeftForeArm", new THREE.Vector3(-0.08, -1, 0.12), weight);
    this.aim("RightArm", new THREE.Vector3(0.13, -1, 0.02 - sway), weight);
    this.aim("RightForeArm", new THREE.Vector3(0.08, -1, 0.12), weight);
  }

  private applyDeskArms(time: number, typing: boolean, weight = 1): void {
    if (typing) {
      const left = Math.sin(time * 9.4) * 0.035;
      const right = Math.sin(time * 9.4 + Math.PI) * 0.035;
      this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.1), weight);
      this.aim("LeftForeArm", new THREE.Vector3(-0.14, -0.28 + left, 1), weight);
      this.aim("RightArm", new THREE.Vector3(0.16, -1, 0.1), weight);
      this.aim("RightForeArm", new THREE.Vector3(0.14, -0.28 + right, 1), weight);
      this.aim("Head", new THREE.Vector3(0, 0.95, 0.28), weight);
    } else {
      this.aim("LeftArm", new THREE.Vector3(-0.2, -1, 0.06), weight);
      this.aim("LeftForeArm", new THREE.Vector3(-0.18, -0.62, 0.82), weight);
      this.aim("RightArm", new THREE.Vector3(0.2, -1, 0.06), weight);
      this.aim("RightForeArm", new THREE.Vector3(0.18, -0.62, 0.82), weight);
      this.aim("Head", new THREE.Vector3(0, 1, 0.12), weight);
    }
  }

  private applyPose(time: number): void {
    const weight = this.blend < 1 ? this.blend * this.blend * (3 - 2 * this.blend) : 1;
    switch (this.mode) {
      case "idleSit":
        this.applySeatedTorso(time, 0.05, weight);
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.4) * 0.12, 1, 0.13), weight);
        this.applyLegs(true, weight);
        this.applyDeskArms(time, false, weight);
        break;
      case "typing":
      case "coding":
        this.applySeatedTorso(time, this.mode === "coding" ? 0.14 : 0.09, weight);
        this.applyLegs(true, weight);
        this.applyDeskArms(time, true, weight);
        if (this.mode === "coding") {
          // Occasional reach for the mouse, on a slow rhythm.
          const reach = Math.sin(time * 0.7);
          this.aim(
            "RightForeArm",
            new THREE.Vector3(0.2 + reach * 0.1, -0.45, 0.95),
            weight,
          );
        }
        break;
      case "testing":
        this.applySeatedTorso(time, 0.07, weight);
        this.applyLegs(true, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.2, -1, 0.12), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.16, -0.5, 0.95), weight);
        this.aim("RightArm", new THREE.Vector3(0.2, -1, 0.12), weight);
        this.aim("RightForeArm", new THREE.Vector3(0.16, -0.5, 0.95), weight);
        // Scan the output: short horizontal head sweeps.
        this.aim(
          "Head",
          new THREE.Vector3(Math.sin(time * 1.7) * 0.28, 0.96, 0.22),
          weight,
        );
        break;
      case "reviewing":
        this.applySeatedTorso(time, 0.1, weight);
        this.applyLegs(true, weight);
        // One hand holds the document, the other points along the lines.
        this.aim("LeftArm", new THREE.Vector3(-0.18, -1, 0.2), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.1, -0.35, 1), weight);
        this.aim("RightArm", new THREE.Vector3(0.2, -1, 0.16), weight);
        this.aim(
          "RightForeArm",
          new THREE.Vector3(0.05 + Math.sin(time * 1.3) * 0.06, -0.3, 1),
          weight,
        );
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.9) * 0.1, 0.82, 0.34), weight);
        break;
      case "planning":
        this.applySeatedTorso(time, 0.12, weight);
        this.applyLegs(true, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.22), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.12, -0.3, 1), weight);
        this.aim("RightArm", new THREE.Vector3(0.16, -1, 0.22), weight);
        this.aim(
          "RightForeArm",
          new THREE.Vector3(0.1, -0.2 + Math.sin(time * 3.1) * 0.05, 1),
          weight,
        );
        this.aim("Head", new THREE.Vector3(0, 0.8, 0.36), weight);
        break;
      case "thinking":
        this.applySeatedTorso(time, 0.08, weight);
        this.aim("Head", new THREE.Vector3(0.16, 0.94, 0.3), weight);
        this.applyLegs(true, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.12), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.12, -0.5, 0.9), weight);
        this.aim("RightArm", new THREE.Vector3(0.16, -0.9, 0.34), weight);
        this.aim("RightForeArm", new THREE.Vector3(-0.15, 0.75, 0.5), weight);
        break;
      case "waiting":
        this.applySeatedTorso(time, 0.05, weight);
        this.applyLegs(true, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.34, -0.92, 0.14), weight);
        this.aim("LeftForeArm", new THREE.Vector3(0.1, -0.3, 0.95), weight);
        this.aim("RightArm", new THREE.Vector3(0.34, -0.92, 0.14), weight);
        this.aim("RightForeArm", new THREE.Vector3(-0.1, -0.3, 0.95), weight);
        // Looks around the room while waiting.
        this.aim(
          "Head",
          new THREE.Vector3(Math.sin(time * 0.55) * 0.5, 0.9, 0.28),
          weight,
        );
        break;
      case "error":
        this.applySeatedTorso(time, 0.16, weight);
        this.applyLegs(true, weight);
        // Hand to head, head slightly shaking: reviewing the problem.
        this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.14), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.12, -0.55, 0.9), weight);
        this.aim("RightArm", new THREE.Vector3(0.2, 0.45, 0.3), weight);
        this.aim("RightForeArm", new THREE.Vector3(-0.5, -0.35, 0.2), weight);
        this.aim(
          "Head",
          new THREE.Vector3(Math.sin(time * 2.4) * 0.14, 0.9, 0.2),
          weight,
        );
        break;
      case "talking": {
        const talk = Math.max(this.speakLevel, 0.15);
        this.applySeatedTorso(time, 0.05, weight);
        this.applyLegs(true, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.2, -1, 0.06), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.18, -0.55, 0.84), weight);
        this.aim(
          "RightArm",
          new THREE.Vector3(0.36, -0.75, 0.42 + Math.sin(time * 2.2) * 0.08 * talk),
          weight,
        );
        this.aim("RightForeArm", new THREE.Vector3(-0.2, 0.55, 0.8), weight);
        // Procedural lip-sync proxy: small nod + jaw dip pulsed by speech energy.
        this.aim(
          "Head",
          new THREE.Vector3(
            Math.sin(time * 1.4) * 0.18,
            1 - Math.abs(Math.sin(time * 8.5)) * 0.06 * talk,
            0.12 + Math.abs(Math.sin(time * 10.5)) * 0.05 * talk,
          ),
          weight,
        );
        break;
      }
      case "talkingStand": {
        const talk = Math.max(this.speakLevel, 0.15);
        // Standing beside a colleague's desk after a real handoff walk.
        this.applySeatedTorso(time, 0.02, weight);
        this.applyLegs(false, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.14, -1, 0.04), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.12, -0.9, 0.28), weight);
        this.aim(
          "RightArm",
          new THREE.Vector3(0.42, -0.62, 0.5 + Math.sin(time * 2.4) * 0.1 * talk),
          weight,
        );
        this.aim("RightForeArm", new THREE.Vector3(-0.15, 0.6, 0.7), weight);
        this.aim(
          "Head",
          new THREE.Vector3(
            Math.sin(time * 1.1) * 0.22,
            1 - Math.abs(Math.sin(time * 8.5)) * 0.05 * talk,
            0.08 + Math.abs(Math.sin(time * 10.5)) * 0.05 * talk,
          ),
          weight,
        );
        break;
      }
      case "meeting":
        this.applySeatedTorso(time, 0.04, weight);
        this.applyLegs(true, weight);
        this.aim("LeftArm", new THREE.Vector3(-0.16, -1, 0.1), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.16, -0.45, 0.9), weight);
        this.aim("RightArm", new THREE.Vector3(0.16, -1, 0.1), weight);
        this.aim("RightForeArm", new THREE.Vector3(0.16, -0.45, 0.9), weight);
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.55) * 0.3, 1, 0.1), weight);
        break;
      case "coffee":
        this.applySeatedTorso(time, 0.06, weight);
        this.aim("Head", new THREE.Vector3(0, 0.96, 0.24), weight);
        this.aim("LeftArm", new THREE.Vector3(-0.14, -1, 0.02), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.08, -1, 0.12), weight);
        this.aim("RightArm", new THREE.Vector3(0.2, -0.72, 0.54), weight);
        this.aim("RightForeArm", new THREE.Vector3(-0.08, 0.15, 1), weight);
        this.applyLegs(false, weight);
        break;
      case "celebrate":
        this.applySeatedTorso(time, 0, weight);
        this.aim("Head", new THREE.Vector3(0, 1, -0.06), weight);
        this.aim("LeftArm", new THREE.Vector3(-0.55, 1, 0.16), weight);
        this.aim("LeftForeArm", new THREE.Vector3(-0.25, 1, 0.15), weight);
        this.aim("RightArm", new THREE.Vector3(0.55, 1, 0.16), weight);
        this.aim("RightForeArm", new THREE.Vector3(0.25, 1, 0.15), weight);
        this.applyLegs(false, weight);
        break;
      case "walking":
      case "handoff":
        break;
      case "offline":
      case "idle":
      default:
        this.applySeatedTorso(time, 0.04, weight);
        this.aim("Head", new THREE.Vector3(Math.sin(time * 0.3) * 0.1, 1, 0.1), weight);
        this.applyLegs(false, weight);
        this.applyStandingArms(time, weight);
        break;
    }
  }
}
