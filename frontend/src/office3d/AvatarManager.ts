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
}

const AVATAR_KEYS = new Set(["businesswoman", "businessman", "man", "woman"]);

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

function desiredMode(employee: Employee | null): AvatarMode {
  if (!employee) return "idleSit";
  if (!employee.online) return "offline";
  const state = employee.animation_state;
  if (state === "typing") return "typing";
  if (state === "talking") return "talking";
  if (state === "thinking") return "thinking";
  if (state === "meeting") return "meeting";
  if (state === "coffee") return "coffee";
  if (state === "celebrate") return "celebrate";
  if (state === "walking" || employee.status === "walking") return "idleSit";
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

    const owner = new HumanAvatar(this.sources.get("businessman")!, "businessman", 0x9fb4ff);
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
      const home = seatForEmployee(this.refs, employee);
      let managed = this.managed.get(employee.id);
      if (managed) {
        managed.employee = employee;
        managed.home = home;
      } else {
        const key = AVATAR_KEYS.has(employee.avatar_key) ? employee.avatar_key : "man";
        const source = this.sources.get(key);
        if (!source) continue;
        const instance = new HumanAvatar(source, key);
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

      const destinationChanged =
        managed.destination !== destinationKey || managed.target.distanceTo(target) > 0.05;

      if (destinationChanged) {
        const from = managed.avatar.container.position;
        managed.destination = destinationKey;
        managed.target.copy(target);
        managed.targetFacing = facing;
        managed.path = this.buildPath(from, target, destinationKey);
        managed.pathIndex = 0;
        if (managed.initialized) {
          managed.avatar.setMode("walking");
        }
      }

      if (!managed.initialized) {
        managed.avatar.setPosition(target.x, target.z);
        managed.avatar.snapFacing(facing);
        managed.initialized = true;
        managed.avatar.setMode(desiredMode(employee));
      }

      managed.avatar.setVisible(true);
      if (this.selected === employee.id) managed.avatar.setSelected(true);
    }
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

  flash(id: string, mode: AvatarMode, seconds = 3.5): void {
    const managed = this.managed.get(id);
    if (!managed) return;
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
        const arrived = avatar.moveTo(waypoint.x, waypoint.z, dt);
        if (arrived) {
          managed.pathIndex += 1;
          if (managed.pathIndex >= managed.path.length) {
            managed.path = [];
            managed.pathIndex = 0;
            avatar.snapFacing(this.destinationFacing(managed));
            avatar.setMode(managed.transient?.mode ?? desiredMode(managed.employee));
          }
        }
      } else {
        if (managed.transient && now >= managed.transient.until) managed.transient = null;
        const mode = managed.transient?.mode ?? desiredMode(managed.employee);
        avatar.setMode(mode);
        if (mode !== "walking") {
          avatar.faceTowards(this.destinationFacing(managed), dt);
        }
      }
      avatar.update(dt);
    }
  }

  private destinationFacing(managed: ManagedAvatar): number {
    return managed.targetFacing;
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
