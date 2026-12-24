import * as THREE from "three";
import type { Employee, Snapshot } from "../types";
import type { GLTF } from "three/addons/loaders/GLTFLoader.js";
import type { OfficeRefs, SeatAnchor } from "./buildOffice";
import { HumanAvatar, type AvatarMode, loadAvatarSource } from "./HumanAvatar";

interface ManagedAvatar {
  id: string;
  avatar: HumanAvatar;
  home: SeatAnchor;
  mode: AvatarMode;
  destination: string;
  target: THREE.Vector3;
  targetFacing: number;
  path: THREE.Vector3[];
  pathIndex: number;
  initialized: boolean;
  employee: Employee | null;
  transient: { mode: AvatarMode; until: number } | null;
  walkSpeed: number;
  /** Set while the avatar is away at a colleague's desk (real A2A handoff). */
  visitUntil: number;
  visitSeconds: number;
  visitTargetId: string | null;
}

const AVATAR_KEYS = new Set(["businesswoman", "businessman", "man", "woman"]);

// Distinct wardrobe tints per generated profession so a sales agent, a
// radiologist and a teacher read differently at a glance in the 3D office.
const ROLE_TINTS: Record<string, number> = {
  radiologist: 0xe8f4f2,
  doctor: 0xe8f4f2,
  "imaging-coordinator": 0x9fd8d2,
  "sales-agent": 0x2fbf71,
  "market-researcher": 0x4aa8ff,
  copywriter: 0xffb84d,
  lawyer: 0x5b4a8a,
  teacher: 0xff8a5c,
  engineer: 0x3d7ea6,
  analyst: 0x7c5cff,
};
const TINT_PALETTE = [0x2fbf71, 0x4aa8ff, 0xffb84d, 0xff8a5c, 0x7c5cff, 0x38c6c6, 0xe85d8a];

function tintFor(employee: Employee): number {
  const role = employee.role_key ?? "";
  return ROLE_TINTS[role] ?? TINT_PALETTE[hashIndex(employee.id, TINT_PALETTE.length)];
}

function hashIndex(value: string, length: number): number {
  if (length <= 0) return 0;
  let hash = 0;
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) >>> 0;
  }
  return hash % length;
}

function seatForEmployee(refs: OfficeRefs, employee: Employee): SeatAnchor {
  const known = refs.seats[employee.id];
  if (known) return known;
  return {
    position: new THREE.Vector3(employee.desk.x, 0, employee.desk.z),
    facing: employee.facing,
  };
}

/**
 * Map a real runtime state to a pose.
 *
 * Order matters: the fine-grained `animation_state` written by the agent
 * runner (coding / testing / reviewing / handoff) wins over the coarse
 * `status`, which only describes the category.
 */
function desiredMode(employee: Employee | null): AvatarMode {
  if (!employee) return "idleSit";
  if (!employee.online) return "offline";
  switch (employee.animation_state) {
    case "coding":
      return "coding";
    case "testing":
      return "testing";
    case "reviewing":
      return "reviewing";
    case "planning":
      return "planning";
    case "typing":
      return "typing";
    case "talking":
      return "talking";
    case "thinking":
      return "thinking";
    case "meeting":
      return "meeting";
    case "coffee":
      return "coffee";
    case "celebrate":
      return "celebrate";
    case "waiting":
      return "waiting";
    case "error":
      return "error";
    case "walking":
    case "handoff":
      // Movement is driven by the path system, not a static pose.
      return "idleSit";
    default:
      break;
  }
  if (employee.status === "waiting") return "waiting";
  if (employee.status === "error") return "error";
  if (employee.status === "working") return "typing";
  if (employee.status === "break") return "coffee";
  return "idleSit";
}

export class AvatarManager {
  private ownerAvatar: HumanAvatar | null = null;
  private readonly refs: OfficeRefs;
  private readonly managed = new Map<string, ManagedAvatar>();
  private readonly sources = new Map<string, GLTF>();
  private selected: string | null = null;
  private ready = false;

  constructor(private readonly scene: THREE.Scene, refs: OfficeRefs) {
    this.refs = refs;
  }

  get owner(): HumanAvatar {
    if (!this.ownerAvatar) throw new Error("Avatars are not loaded yet");
    return this.ownerAvatar;
  }

  async load(onProgress?: (fraction: number) => void): Promise<void> {
    const keys = ["businesswoman", "businessman", "man", "woman"];
    let done = 0;
    await Promise.all(
      keys.map(async (key) => {
        const source = await loadAvatarSource(key);
        this.sources.set(key, source);
        done += 1;
        onProgress?.(done / keys.length);
      }),
    );

    const owner = new HumanAvatar(this.sources.get("businessman")!, "businessman", 0x9fb4ff, {
      phase: 1.7,
      tempo: 1.04,
    });
    owner.snapFacing(this.refs.ownerSeat.facing);
    owner.setPosition(this.refs.ownerSeat.position.x, this.refs.ownerSeat.position.z);
    owner.setMode("idleSit");
    this.scene.add(owner.container);
    this.ownerAvatar = owner;
    this.ready = true;
  }

  applySnapshot(snapshot: Snapshot): void {
    if (!this.ready) return;
    for (const employee of snapshot.employees) {
      const released = employee.archived
        || (employee.origin === "dynamic" && employee.pod_status === "none"
            && employee.location === "archive");
      if (released) {
        this.managed.get(employee.id)?.avatar.setVisible(false);
        continue;
      }
      const home = seatForEmployee(this.refs, employee);
      let managed = this.managed.get(employee.id);
      if (managed) {
        managed.employee = employee;
        managed.home = home;
      } else {
        const key = AVATAR_KEYS.has(employee.avatar_key) ? employee.avatar_key : "man";
        const source = this.sources.get(key);
        if (!source) continue;
        // Deterministic per-employee phase and tempo: two colleagues with the
        // same seat never breathe or type on the same beat.
        const seed = hashIndex(employee.id, 1000);
        const instance = new HumanAvatar(source, key, tintFor(employee), {
          phase: (seed % 628) / 100,
          tempo: 0.9 + ((seed >> 3) % 17) / 100,
        });
        instance.setPosition(home.position.x, home.position.z);
        instance.snapFacing(home.facing);
        instance.setMode("idleSit");
        this.scene.add(instance.container);
        managed = {
          id: employee.id,
          avatar: instance,
          home,
          mode: "idleSit",
          destination: "home",
          target: home.position.clone(),
          targetFacing: home.facing,
          path: [],
          pathIndex: 0,
          initialized: false,
          employee,
          transient: null,
          walkSpeed: 1.18 + ((seed >> 5) % 9) / 100,
          visitUntil: 0,
          visitSeconds: 0,
          visitTargetId: null,
        };
        this.managed.set(employee.id, managed);
      }

      const breakState =
        employee.status === "break" ||
        employee.animation_state === "coffee" ||
        employee.location === "coffee";
      const meetingState =
        employee.status === "meeting" ||
        employee.animation_state === "meeting" ||
        employee.location === "meeting";
      const activeMeeting =
        snapshot.meetings.find((meeting) => meeting.participants.includes(employee.id)) ??
        snapshot.meetings[0];
      const meetingParticipants = activeMeeting?.participants ?? [];
      const visiting = managed.visitTargetId !== null;
      let destinationKey = "home";
      let target = home.position.clone();
      let facing = home.facing;
      if (!employee.online) {
        destinationKey = "offline";
      } else if (meetingState && activeMeeting) {
        const seats = this.refs.meetingSeats;
        const participantIndex = meetingParticipants.indexOf(employee.id);
        const index =
          participantIndex >= 0
            ? participantIndex % seats.length
            : hashIndex(employee.id, seats.length);
        const seat = seats[index] ?? seats[0];
        destinationKey = "meeting";
        target = seat.position.clone();
        facing = seat.facing;
      } else if (breakState) {
        const spots = this.refs.coffeeSpots;
        const coffeeSpot = spots[hashIndex(employee.id, spots.length)] ?? spots[0];
        destinationKey = "coffee";
        target = coffeeSpot.position.clone();
        facing = coffeeSpot.facing;
      }

      if (!managed.initialized) {
        managed.avatar.setPosition(target.x, target.z);
        managed.avatar.snapFacing(facing);
        managed.initialized = true;
        managed.avatar.setMode(desiredMode(employee));
      } else if (!visiting && managed.visitTargetId === null) {
        const destinationChanged =
          managed.destination !== destinationKey || managed.target.distanceTo(target) > 0.05;
        if (destinationChanged) {
          const from = managed.avatar.container.position;
          managed.destination = destinationKey;
          managed.target.copy(target);
          managed.targetFacing = facing;
          managed.path = this.buildPath(from, target, destinationKey);
          managed.pathIndex = 0;
          managed.avatar.setMode("walking");
        }
      }

      managed.avatar.setVisible(true);
      if (this.selected === employee.id) managed.avatar.setSelected(true);
    }
  }

  /**
   * Send an employee to a colleague's desk for a while, then back home.
   *
   * Triggered by a real delegation event (`agent.task_assigned`), so the walk
   * is evidence that a handoff happened — not ambient movement.
   */
  visit(fromId: string, targetId: string, seconds = 8): void {
    const from = this.managed.get(fromId);
    const target = this.managed.get(targetId);
    if (!from || !target) return;
    const home = target.home;
    const spot = new THREE.Vector3(
      home.position.x + Math.sin(home.facing) * 0.95,
      0,
      home.position.z + Math.cos(home.facing) * 0.95,
    );
    const current = from.avatar.container.position;
    from.visitTargetId = targetId;
    from.visitSeconds = seconds;
    from.visitUntil = 0;
    from.destination = "visit";
    from.target.copy(spot);
    from.targetFacing = Math.atan2(home.position.x - spot.x, home.position.z - spot.z);
    if (current.distanceTo(spot) < 0.25) {
      // Already there: just stand and talk for the visit window.
      from.visitUntil = performance.now() + seconds * 1000;
      from.avatar.setMode("talkingStand");
      return;
    }
    from.path = this.buildPath(current, spot, "home");
    from.pathIndex = 0;
    from.avatar.setMode("walking");
  }

  private buildPath(from: THREE.Vector3, destination: THREE.Vector3, destinationKey: string): THREE.Vector3[] {
    const path: THREE.Vector3[] = [];
    const centralZ = -4.42;
    if (destinationKey === "coffee") {
      path.push(new THREE.Vector3(from.x, 0, centralZ));
      path.push(new THREE.Vector3(4.35, 0, -4.95));
    } else if (destinationKey === "meeting") {
      path.push(new THREE.Vector3(from.x, 0, centralZ));
      path.push(new THREE.Vector3(6.9, 0, -4.65));
    } else if (from.z < -5.3) {
      if (from.x > 5.2) path.push(new THREE.Vector3(6.9, 0, -4.65));
      else path.push(new THREE.Vector3(4.35, 0, -4.95));
      path.push(new THREE.Vector3(destination.x, 0, centralZ));
    }
    if (path.length === 0 || path[path.length - 1].distanceTo(destination) > 0.05) {
      path.push(destination.clone());
    }
    return path;
  }

  setSpeaking(id: string, level: number): void {
    this.managed.get(id)?.avatar.setSpeaking(level);
  }

  flash(id: string, mode: AvatarMode, seconds = 3.5): void {
    const managed = this.managed.get(id);
    if (!managed) return;
    // While away at a colleague's desk the visit itself is the story; a
    // seated pose would sink the standing body into the floor.
    if (managed.visitTargetId !== null) return;
    managed.transient = { mode, until: performance.now() + seconds * 1000 };
    if (managed.path.length === 0) managed.avatar.setMode(mode);
  }

  clearFlash(id: string): void {
    const managed = this.managed.get(id);
    if (managed) managed.transient = null;
  }

  setSelected(id: string | null): void {
    if (this.selected === id) return;
    if (this.selected) this.managed.get(this.selected)?.avatar.setSelected(false);
    this.selected = id;
    if (id && id !== "owner") this.managed.get(id)?.avatar.setSelected(true);
  }

  update(dt: number): void {
    this.ownerAvatar?.update(dt);
    const now = performance.now();
    for (const managed of this.managed.values()) {
      const { avatar } = managed;
      if (managed.path.length > 0) {
        const waypoint = managed.path[managed.pathIndex];
        const arrived = avatar.moveTo(waypoint.x, waypoint.z, dt, managed.walkSpeed);
        if (arrived) {
          managed.pathIndex += 1;
          if (managed.pathIndex >= managed.path.length) {
            managed.path = [];
            managed.pathIndex = 0;
            avatar.snapFacing(managed.targetFacing);
            if (managed.visitTargetId !== null) {
              // Arrived at the colleague: the visit clock starts now, so a
              // long walk across the office never eats the meeting time.
              managed.visitUntil = performance.now() + managed.visitSeconds * 1000;
              avatar.setMode("talkingStand");
            } else {
              avatar.setMode(managed.transient?.mode ?? desiredMode(managed.employee));
            }
          }
        }
        continue;
      }

      if (managed.visitTargetId !== null) {
        if (managed.visitUntil > 0 && now >= managed.visitUntil) {
          // Visit over: walk back to the assigned seat.
          managed.visitUntil = 0;
          managed.visitTargetId = null;
          const home = managed.home;
          managed.destination = "home";
          managed.target.copy(home.position);
          managed.targetFacing = home.facing;
          managed.path = this.buildPath(avatar.container.position, home.position, "home");
          managed.pathIndex = 0;
          managed.transient = null;
          avatar.setMode("walking");
        }
        avatar.update(dt);
        continue;
      }

      if (managed.transient && now >= managed.transient.until) managed.transient = null;
      const mode = managed.transient?.mode ?? desiredMode(managed.employee);
      avatar.setMode(mode);
      if (mode !== "walking") {
        avatar.faceTowards(managed.targetFacing, dt);
      }
      avatar.update(dt);
    }
  }

  /** Read-only view used by the acceptance test to inspect real behaviour. */
  debugState(): Array<{ id: string; mode: string; x: number; z: number; seated: boolean; path: number }> {
    return [...this.managed.values()].map((managed) => ({
      id: managed.id,
      mode: managed.avatar.currentMode,
      x: Number(managed.avatar.container.position.x.toFixed(3)),
      z: Number(managed.avatar.container.position.z.toFixed(3)),
      seated: managed.avatar.isSeated,
      path: managed.path.length,
    }));
  }

  getHeadPosition(id: string, target: THREE.Vector3): THREE.Vector3 | null {
    if (id === "owner") {
      if (!this.ownerAvatar) return null;
      this.ownerAvatar.headPosition(target);
      return target;
    }
    const managed = this.managed.get(id);
    if (!managed) return null;
    managed.avatar.headPosition(target);
    return target;
  }

  getWorldPosition(id: string, target: THREE.Vector3): THREE.Vector3 | null {
    if (id === "owner") {
      return this.ownerAvatar ? this.ownerAvatar.worldPosition(target) : null;
    }
    const managed = this.managed.get(id);
    if (!managed) return null;
    return managed.avatar.worldPosition(target);
  }

  getPickables(): THREE.Object3D[] {
    const objects: THREE.Object3D[] = [];
    if (this.ownerAvatar) objects.push(this.ownerAvatar.container);
    for (const managed of this.managed.values()) objects.push(managed.avatar.container);
    return objects;
  }

  employeeFromObject(object: THREE.Object3D | null): string | null {
    let current: THREE.Object3D | null = object;
    while (current) {
      if (current === this.ownerAvatar?.container) return "owner";
      for (const managed of this.managed.values()) {
        if (current === managed.avatar.container) return managed.id;
      }
      current = current.parent;
    }
    return null;
  }
}
