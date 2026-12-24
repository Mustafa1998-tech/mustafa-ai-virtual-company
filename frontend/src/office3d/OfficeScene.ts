import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import type { Employee, Presentation, Snapshot } from "../types";
import { AvatarManager } from "./AvatarManager";
import { addDynamicWorkstation, buildOffice, type OfficeRefs } from "./buildOffice";
import { createMaterials } from "./materials";
import type { AvatarMode } from "./HumanAvatar";

interface OfficeSceneCallbacks {
  onSelect?: (id: string | null) => void;
  onCameraMode?: (orbit: boolean) => void;
}

interface LabelEntry {
  element: HTMLButtonElement;
  name: HTMLElement;
  role: HTMLElement;
  status: HTMLElement;
  dot: HTMLElement;
  offset: [number, number];
}

export type CameraPreset = "overview" | "ceo" | "development" | "meeting" | "pods";
export type LightingMode = "day" | "night";

const STATUS_LABELS: Record<string, string> = {
  online: "يعمل",
  thinking: "يفكر",
  talking: "يتحدث",
  meeting: "في اجتماع",
  waiting: "بانتظار موافقة",
  break: "استراحة",
  error: "يحتاج انتباه",
  offline: "غير متصل",
};

const OWNER_LABEL = {
  name: "المدير التنفيذي",
  role: "(Mustafa)",
};

const LABEL_OFFSETS: Record<string, [number, number]> = {
  owner: [-8, -6],
  "ceo-assistant": [-14, -4],
  cto: [10, -8],
  developer: [18, -6],
  "qa-engineer": [-12, -8],
};

const FINE_STATES = new Set([
  "coding",
  "testing",
  "reviewing",
  "planning",
  "typing",
  "thinking",
  "talking",
  "handoff",
  "meeting",
  "coffee",
  "celebrate",
  "waiting",
  "error",
]);

function effectiveVisualState(employee: Employee): string {
  return FINE_STATES.has(employee.animation_state) ? employee.animation_state : employee.status;
}

function statusTone(status: string, online: boolean): string {
  if (!online) return "offline";
  if (status === "break") return "break";
  if (status === "waiting") return "waiting";
  if (status === "error") return "error";
  if (status === "meeting") return "meeting";
  if (status === "thinking" || status === "reviewing" || status === "planning") return "thinking";
  if (status === "talking" || status === "handoff") return "talking";
  if (status === "coding" || status === "testing" || status === "typing" || status === "working") {
    return "online";
  }
  return "online";
}

export class OfficeScene {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera: THREE.PerspectiveCamera;
  readonly controls: OrbitControls;
  readonly avatars: AvatarManager;
  private readonly refs: OfficeRefs;
  private readonly labelsLayer: HTMLElement;
  private readonly labels = new Map<string, LabelEntry>();
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointer = new THREE.Vector2();
  private readonly projected = new THREE.Vector3();
  private readonly clock = new THREE.Clock();
  private readonly homeTarget = new THREE.Vector3(0.55, 0.55, -2.35);
  private readonly homePosition = new THREE.Vector3(0.55, 10.4, 13.9);
  private readonly tween = {
    active: false,
    start: 0,
    duration: 850,
    fromPosition: new THREE.Vector3(),
    toPosition: new THREE.Vector3(),
    fromTarget: new THREE.Vector3(),
    toTarget: new THREE.Vector3(),
  };
  private pointerDown = { x: 0, y: 0 };
  private scale = 1;
  private frame = 0;
  private orbitMode = false;
  private lights: {
    hemisphere: THREE.HemisphereLight;
    ambient: THREE.AmbientLight;
    key: THREE.DirectionalLight;
    fill: THREE.DirectionalLight;
    rim: THREE.DirectionalLight;
  } | null = null;
  private lighting: LightingMode = "day";
  private frameTimeEma = 16;
  private qualityCooldown = 0;
  private orbitPending = false;
  private readonly orbitTarget = new THREE.Vector3(0.3, 1.0, 0.0);
  private disposeFns: Array<() => void> = [];

  constructor(
    private readonly canvas: HTMLCanvasElement,
    labelsLayer: HTMLElement,
    private readonly callbacks: OfficeSceneCallbacks = {},
  ) {
    this.labelsLayer = labelsLayer;
    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.7));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.02;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.scene.fog = new THREE.Fog(0x101a22, 34, 78);

    const params = new URLSearchParams(window.location.search);
    const num = (key: string, fallback: number): number => {
      const raw = params.get(key);
      const value = raw === null ? Number.NaN : Number(raw);
      return Number.isFinite(value) ? value : fallback;
    };
    this.homePosition.set(num("cx", 1.8), num("cy", 9.4), num("cz", 18.6));
    this.homeTarget.set(num("tx", 1.6), num("ty", 0.7), num("tz", -0.6));

    this.camera = new THREE.PerspectiveCamera(num("fov", 46), 1, 0.1, 90);
    this.camera.position.copy(this.homePosition);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.copy(this.homeTarget);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.075;
    this.controls.enablePan = false;
    this.controls.minDistance = 7;
    this.controls.maxDistance = 31;
    this.controls.minPolarAngle = 0.32;
    this.controls.maxPolarAngle = Math.PI / 2 - 0.06;
    this.controls.zoomSpeed = 0.75;
    this.controls.update();

    const materials = createMaterials();
    this.refs = buildOffice(materials);
    this.scene.add(this.refs.group);
    this.avatars = new AvatarManager(this.scene, this.refs);
    this.setupEnvironment();
    this.addLights();
    const hour = new Date().getHours();
    this.setLighting(hour >= 6 && hour < 18 ? "day" : "night");
    this.addOwnerLabel();
    this.bindEvents();
    this.resize();
    this.renderer.setAnimationLoop(() => this.tick());
  }

  private setupEnvironment(): void {
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    const environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environment = environment;
    this.scene.environmentIntensity = 0.38;
    pmrem.dispose();
  }

  private addLights(): void {
    const hemisphere = new THREE.HemisphereLight(0xf4f8ff, 0x9a8f7e, 0.82);
    this.scene.add(hemisphere);
    const ambient = new THREE.AmbientLight(0xffffff, 0.24);
    this.scene.add(ambient);

    const key = new THREE.DirectionalLight(0xffedcd, 1.65);
    key.position.set(-7.5, 14.5, 8.5);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.radius = 4;
    key.shadow.camera.left = -16;
    key.shadow.camera.right = 16;
    key.shadow.camera.top = 14;
    key.shadow.camera.bottom = -14;
    key.shadow.camera.near = 1;
    key.shadow.camera.far = 40;
    key.shadow.bias = -0.0006;
    key.shadow.normalBias = 0.025;
    this.scene.add(key);

    const fill = new THREE.DirectionalLight(0xcfe4ff, 0.42);
    fill.position.set(10, 7, 9);
    this.scene.add(fill);

    const rim = new THREE.DirectionalLight(0xffffff, 0.24);
    rim.position.set(0, 5, -9);
    this.scene.add(rim);
    this.lights = { hemisphere, ambient, key, fill, rim };
  }

  /** Day/night office lighting. Initial mode follows the local clock. */
  setLighting(mode: LightingMode): LightingMode {
    this.lighting = mode;
    if (!this.lights) return mode;
    const { hemisphere, ambient, key, fill, rim } = this.lights;
    if (mode === "night") {
      hemisphere.intensity = 0.34;
      hemisphere.color.set(0x8fb4e8);
      ambient.intensity = 0.12;
      key.intensity = 0.55;
      key.color.set(0xbcd4ff);
      fill.intensity = 0.22;
      rim.intensity = 0.4;
      this.renderer.toneMappingExposure = 0.72;
      this.scene.environmentIntensity = 0.2;
    } else {
      hemisphere.intensity = 0.82;
      hemisphere.color.set(0xf4f8ff);
      ambient.intensity = 0.24;
      key.intensity = 1.65;
      key.color.set(0xffedcd);
      fill.intensity = 0.42;
      rim.intensity = 0.24;
      this.renderer.toneMappingExposure = 1.02;
      this.scene.environmentIntensity = 0.38;
    }
    document.body.dataset.lighting = mode;
    return mode;
  }

  toggleLighting(): LightingMode {
    return this.setLighting(this.lighting === "day" ? "night" : "day");
  }

  getLighting(): LightingMode {
    return this.lighting;
  }

  /** Named camera viewpoints for demos and executive walkthroughs. */
  goToPreset(preset: CameraPreset): void {
    this.leaveOrbit();
    if (preset === "overview") {
      this.tweenCamera(this.homePosition, this.homeTarget);
      return;
    }
    if (preset === "ceo") {
      this.focus("owner");
      return;
    }
    if (preset === "meeting") {
      this.focus("meeting");
      return;
    }
    if (preset === "pods") {
      const target = new THREE.Vector3(0, 0.8, 5.6);
      this.tweenCamera(new THREE.Vector3(0, 6.2, 16.8), target);
      return;
    }
    // Development floor: midpoint between developer and QA desks.
    const target = new THREE.Vector3(-0.5, 1.0, 3.0);
    this.tweenCamera(new THREE.Vector3(-0.5, 4.4, 10.6), target);
  }

  private addOwnerLabel(): void {
    this.createLabel("owner", OWNER_LABEL.name, OWNER_LABEL.role, true);
  }

  private createLabel(id: string, name: string, role: string, active: boolean): LabelEntry {
    const element = document.createElement("button");
    element.type = "button";
    element.className = `agent-label ${active ? "is-active" : ""}`;
    element.dataset.employee = id;
    const dot = document.createElement("span");
    dot.className = "agent-dot";
    const content = document.createElement("span");
    content.className = "agent-copy";
    const nameElement = document.createElement("span");
    nameElement.className = "agent-name";
    nameElement.textContent = name;
    const roleElement = document.createElement("span");
    roleElement.className = "agent-role";
    roleElement.textContent = role;
    const statusElement = document.createElement("span");
    statusElement.className = "agent-status";
    statusElement.textContent = STATUS_LABELS.online;
    content.append(nameElement, roleElement, statusElement);
    element.append(dot, content);
    element.addEventListener("click", (event) => {
      event.stopPropagation();
      this.callbacks.onSelect?.(id);
    });
    this.labelsLayer.appendChild(element);
    const entry = {
      element,
      name: nameElement,
      role: roleElement,
      status: statusElement,
      dot,
      offset: LABEL_OFFSETS[id] ?? [0, 0],
    };
    this.labels.set(id, entry);
    return entry;
  }

  async init(onProgress?: (fraction: number, note: string) => void): Promise<void> {
    onProgress?.(0.2, "بناء المكتب ثلاثي الأبعاد");
    await this.avatars.load((fraction) => onProgress?.(0.25 + fraction * 0.7, "تحميل نماذج الموظفين"));
    onProgress?.(1, "جاهز");
  }

  applySnapshot(snapshot: Snapshot): void {
    for (const employee of snapshot.employees) {
      if (employee.archived) continue;
      if (employee.pod_status === "assigned") {
        // Seat inside the prebuilt glass pod; no duplicate workstation.
        this.refs.seats[employee.id] = {
          position: new THREE.Vector3(employee.desk.x, 0, employee.desk.z - 0.84),
          facing: 0,
        };
        this.refs.focusPoints[employee.id] =
          new THREE.Vector3(employee.desk.x, 1.1, employee.desk.z);
      } else if (employee.pod_status === "queued") {
        this.refs.seats[employee.id] = {
          position: new THREE.Vector3(employee.desk.x, 0, employee.desk.z),
          facing: Math.PI,
        };
        this.refs.focusPoints[employee.id] =
          new THREE.Vector3(employee.desk.x, 1.1, employee.desk.z);
      } else if (!this.refs.seats[employee.id] && employee.provisioning_status === "ready"
                 && employee.origin !== "dynamic") {
        addDynamicWorkstation(this.refs, employee.id, employee.desk.x, employee.desk.z, employee.facing, employee.office_type === "private");
      }
    }
    this.avatars.applySnapshot(snapshot);
    for (const employee of snapshot.employees) {
      if (employee.archived
          || (employee.origin === "dynamic" && employee.pod_status === "none"
              && employee.location === "archive")) {
        this.labels.get(employee.id)?.element.remove();
        this.labels.delete(employee.id);
        continue;
      }
      let entry = this.labels.get(employee.id);
      if (!entry) {
        entry = this.createLabel(employee.id, employee.name, `(${employee.title_en})`, false);
      }
      entry.name.textContent = employee.name;
      entry.role.textContent = employee.pod_label
        ? employee.pod_label
        : employee.pod_status === "queued"
          ? "انتظار مكتب"
          : `(${employee.title_en})`;
      entry.element.style.setProperty("--pod-color", employee.pod_color ?? "#2fbf71");
      const tone = statusTone(effectiveVisualState(employee), employee.online);
      entry.element.dataset.status = tone;
      entry.status.textContent = employee.lifecycle_status === "waiting_approval"
        ? "بانتظار موافقة"
        : employee.pod_status === "queued"
          ? "قائمة انتظار المكاتب"
          : STATUS_LABELS[tone] ?? tone;
      entry.element.classList.toggle("is-offline", !employee.online);
      entry.element.title = `${employee.title} — ${employee.model}`;
    }
    if (this.avatars.owner) {
      const owner = this.labels.get("owner")!;
      owner.element.dataset.status = "online";
      owner.status.textContent = "القيادة";
    }
  }

  flash(id: string, mode: AvatarMode, seconds = 3.5): void {
    this.avatars.flash(id, mode, seconds);
  }

  setSpeaking(id: string, level: number): void {
    this.avatars.setSpeaking(id, level);
  }

  /** Mirror the active presentation onto the real 3D showcase TV. */
  setShowcasePresentation(presentation: Presentation | null): void {
    if (!presentation) {
      this.refs.tvUpdate(null);
      return;
    }
    const slides = Array.isArray(presentation.slides) ? presentation.slides : [];
    const index = Math.max(
      0,
      Math.min(Number(presentation.current_slide ?? 0), Math.max(0, slides.length - 1)),
    );
    const slide = slides[index];
    this.refs.tvUpdate({
      title: presentation.title,
      slideTitle: slide?.title || presentation.title,
      slideContent: slide?.content || presentation.summary || "",
      presenter:
        presentation.presenter_name || presentation.presenter_employee_id || "",
      project: presentation.project_name || "",
      index: slides.length ? index : 0,
      total: slides.length,
      status: presentation.status,
      appUrl: presentation.app_url || "",
    });
  }

  getCameraState(): { x: number; y: number; z: number; yaw: number } {
    const dx = this.camera.position.x - this.controls.target.x;
    const dz = this.camera.position.z - this.controls.target.z;
    return { x: this.camera.position.x, y: this.camera.position.y, z: this.camera.position.z, yaw: Math.atan2(dx, dz) };
  }

  /** Live head position for spatial audio (follows walking/handoff/meeting). */
  getAvatarAudioPosition(id: string): { x: number; y: number; z: number } | null {
    const position = this.avatars.getHeadPosition(id, this.projected);
    return position ? { x: position.x, y: position.y, z: position.z } : null;
  }

  /** Real A2A handoff: walk to the colleague's desk, talk, then return. */
  handoff(fromId: string, toId: string, seconds = 8): void {
    this.avatars.visit(fromId, toId, seconds);
  }

  /** Read-only snapshot of live character state, used by the E2E test. */
  avatarDebug(): Array<{ id: string; mode: string; x: number; z: number; seated: boolean; path: number }> {
    return this.avatars.debugState();
  }

  select(id: string | null): void {
    this.avatars.setSelected(id);
    for (const [labelId, label] of this.labels) {
      label.element.classList.toggle("is-selected", labelId === id);
    }
  }

  resetCamera(): void {
    this.leaveOrbit();
    this.tweenCamera(this.homePosition, this.homeTarget);
  }

  toggle360(): boolean {
    if (this.orbitMode || this.orbitPending) {
      this.leaveOrbit();
      this.resetCamera();
      return false;
    }
    const offset = this.camera.position.clone().sub(this.orbitTarget);
    const azimuth = Number.isFinite(Math.atan2(offset.x, offset.z)) ? Math.atan2(offset.x, offset.z) : 0;
    const distance = 7.9;
    const polar = 1.25;
    const horizontal = distance * Math.sin(polar);
    const position = new THREE.Vector3(
      this.orbitTarget.x + Math.sin(azimuth) * horizontal,
      this.orbitTarget.y + Math.cos(polar) * distance,
      this.orbitTarget.z + Math.cos(azimuth) * horizontal,
    );
    this.orbitPending = true;
    this.callbacks.onCameraMode?.(true);
    this.tweenCamera(position, this.orbitTarget.clone(), 1000);
    return true;
  }

  private leaveOrbit(): void {
    if (!this.orbitMode && !this.orbitPending) return;
    this.orbitMode = false;
    this.orbitPending = false;
    this.controls.autoRotate = false;
    this.controls.minDistance = 7;
    this.controls.maxDistance = 31;
    this.controls.minPolarAngle = 0.32;
    this.controls.maxPolarAngle = Math.PI / 2 - 0.06;
    this.callbacks.onCameraMode?.(false);
  }

  focus(id: string): void {
    this.leaveOrbit();
    const point = this.refs.focusPoints[id];
    if (!point) {
      this.resetCamera();
      return;
    }
    const position = point.clone().add(new THREE.Vector3(0, 3.1, 6.2));
    this.tweenCamera(position, point.clone().add(new THREE.Vector3(0, 0.05, 0)));
  }

  zoom(direction: "in" | "out"): void {
    this.leaveOrbit();
    const target = this.controls.target;
    const offset = this.camera.position.clone().sub(target);
    const distance = offset.length();
    const next = THREE.MathUtils.clamp(distance * (direction === "in" ? 0.86 : 1.16), 8, 29);
    offset.setLength(next);
    this.tweenCamera(target.clone().add(offset), target.clone(), 320);
  }

  private tweenCamera(position: THREE.Vector3, target: THREE.Vector3, duration = 850): void {
    this.tween.active = true;
    this.tween.start = performance.now();
    this.tween.duration = duration;
    this.tween.fromPosition.copy(this.camera.position);
    this.tween.toPosition.copy(position);
    this.tween.fromTarget.copy(this.controls.target);
    this.tween.toTarget.copy(target);
  }

  private bindEvents(): void {
    const resize = () => this.resize();
    window.addEventListener("resize", resize);
    this.disposeFns.push(() => window.removeEventListener("resize", resize));

    const pointerDown = (event: PointerEvent) => {
      this.pointerDown = { x: event.clientX, y: event.clientY };
    };
    const pointerUp = (event: PointerEvent) => {
      const moved = Math.hypot(event.clientX - this.pointerDown.x, event.clientY - this.pointerDown.y);
      if (moved > 6) return;
      const id = this.pick(event.clientX, event.clientY);
      this.callbacks.onSelect?.(id);
    };
    let hoverFrame = 0;
    const pointerMove = (event: PointerEvent) => {
      if (hoverFrame) return;
      hoverFrame = requestAnimationFrame(() => {
        hoverFrame = 0;
        const id = this.pick(event.clientX, event.clientY);
        this.canvas.style.cursor = id ? "pointer" : "default";
      });
    };
    const doubleClick = (event: MouseEvent) => {
      const id = this.pick(event.clientX, event.clientY);
      if (id) this.focus(id);
    };
    this.canvas.addEventListener("pointerdown", pointerDown);
    this.canvas.addEventListener("pointerup", pointerUp);
    this.canvas.addEventListener("pointermove", pointerMove);
    this.canvas.addEventListener("dblclick", doubleClick);
    this.disposeFns.push(() => {
      this.canvas.removeEventListener("pointerdown", pointerDown);
      this.canvas.removeEventListener("pointerup", pointerUp);
      this.canvas.removeEventListener("pointermove", pointerMove);
      this.canvas.removeEventListener("dblclick", doubleClick);
    });
  }

  private pick(clientX: number, clientY: number): string | null {
    const rect = this.canvas.getBoundingClientRect();
    this.pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1;
    this.pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointer, this.camera);
    if (this.raycaster.intersectObject(this.refs.tvScreen, false).length > 0) {
      return "__showcase__";
    }
    const hits = this.raycaster.intersectObjects(this.avatars.getPickables(), true);
    if (hits.length === 0) return null;
    return this.avatars.employeeFromObject(hits[0].object);
  }

  private resize(): void {
    const width = window.innerWidth;
    const height = window.innerHeight;
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.scale = width / 1672;
  }

  private tick(): void {
    const rawDt = this.clock.getDelta();
    const dt = Math.min(rawDt, 0.05);
    // Adaptive quality: trade pixel ratio for a stable frame rate on
    // weaker GPUs instead of letting the whole office stutter.
    if (rawDt > 0 && rawDt < 0.25) {
      this.frameTimeEma = this.frameTimeEma * 0.95 + rawDt * 1000 * 0.05;
      if (--this.qualityCooldown <= 0) {
        this.qualityCooldown = 180;
        const current = this.renderer.getPixelRatio();
        const ceiling = Math.min(window.devicePixelRatio || 1, 1.7);
        if (this.frameTimeEma > 26 && current > 0.75) {
          this.renderer.setPixelRatio(Math.max(0.75, current - 0.25));
        } else if (this.frameTimeEma < 13 && current < ceiling) {
          this.renderer.setPixelRatio(Math.min(ceiling, current + 0.25));
        }
      }
    }
    // When the tab is hidden there is nothing to show; skip all character and
    // camera work so a backgrounded office does not burn CPU/GPU.
    if (document.visibilityState === "hidden") {
      this.renderer.render(this.scene, this.camera);
      return;
    }
    this.frame += 1;
    this.avatars.update(dt);
    this.controls.update();
    if (this.tween.active) {
      const progress = Math.min(1, (performance.now() - this.tween.start) / this.tween.duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      this.camera.position.lerpVectors(this.tween.fromPosition, this.tween.toPosition, eased);
      this.controls.target.lerpVectors(this.tween.fromTarget, this.tween.toTarget, eased);
      if (progress >= 1) {
        this.tween.active = false;
        if (this.orbitPending) {
          this.orbitPending = false;
          this.orbitMode = true;
          this.controls.minDistance = 4.5;
          this.controls.maxDistance = 8.2;
          // The camera orbits a full 360° around the office at seated eye
          // height, always staying above the floor and below the ceiling.
          this.controls.minPolarAngle = 0.38;
          this.controls.maxPolarAngle = Math.PI / 2 - 0.08;
          this.controls.autoRotateSpeed = 1.6;
          this.controls.autoRotate = true;
        }
      }
    }
    this.updateLabels();
    this.renderer.render(this.scene, this.camera);
  }

  private updateLabels(): void {
    const width = window.innerWidth;
    const height = window.innerHeight;
    const placed: Array<{ x: number; y: number }> = [];
    for (const [id, label] of this.labels) {
      const position = this.avatars.getHeadPosition(id, this.projected);
      if (!position) {
        label.element.style.display = "none";
        continue;
      }
      position.project(this.camera);
      if (position.z > 1 || position.z < -1) {
        label.element.style.display = "none";
        continue;
      }
      const x = (position.x * 0.5 + 0.5) * width + label.offset[0] * this.scale;
      let y = (-position.y * 0.5 + 0.5) * height + label.offset[1] * this.scale;
      while (placed.some((item) => Math.abs(item.x - x) < 170 * this.scale && Math.abs(item.y - y) < 62 * this.scale)) {
        y -= 66 * this.scale;
      }
      if (x < -80 || x > width + 80 || y < 80 || y > height + 60) {
        label.element.style.display = "none";
        continue;
      }
      label.element.style.display = "";
      label.element.style.transform = `translate(-50%, -100%) translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
      placed.push({ x, y });
    }
  }

  dispose(): void {
    this.renderer.setAnimationLoop(null);
    for (const fn of this.disposeFns) fn();
    this.disposeFns = [];
    this.controls.dispose();
    this.renderer.dispose();
  }
}
