import type { Employee, SpeechResponse } from "../types";
import { api } from "../services/api";

export interface AudioSettings {
  enabled: boolean;
  voiceVolume: number;
  ambientEnabled: boolean;
  ambientVolume: number;
  meetingVolume: number;
  spatialEnabled: boolean;
  muted: Set<string>;
  focusEmployee: string; // empty = everyone
}

type SpeakerState = {
  employeeId: string;
  until: number;
  level: number;
};

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function makeNoiseBuffer(ctx: AudioContext, seconds: number): AudioBuffer {
  const length = Math.floor(ctx.sampleRate * seconds);
  const buffer = ctx.createBuffer(1, length, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < length; i += 1) data[i] = Math.random() * 2 - 1;
  return buffer;
}

/**
 * Real-time office audio: synthesized ambience + spatialized TTS playback.
 *
 * No audio plays before `unlock()` is called from a user gesture. All sound is
 * local (WebAudio + clips served by the local backend). Nothing is recorded.
 */
export class OfficeAudio {
  private ctx: AudioContext | null = null;
  private master: GainNode | null = null;
  private voiceBus: GainNode | null = null;
  private ambientBus: GainNode | null = null;
  private noise: AudioBuffer | null = null;
  private ambientStarted = false;
  private ambientTimer: number | null = null;
  private unlocked = false;
  private readonly panners = new Map<string, PannerNode>();
  private readonly gains = new Map<string, GainNode>();
  private readonly lastSpoken = new Map<string, { text: string; at: number }>();
  private queue: Promise<void> = Promise.resolve();
  private currentSource: AudioBufferSourceNode | null = null;
  private currentSpeaker: string | null = null;
  private speaking: SpeakerState | null = null;

  /** Fired when a clip actually starts playing (used to sync captions). */
  onSpeakStart: ((employeeId: string, text: string) => void) | null = null;

  readonly settings: AudioSettings = {
    enabled: false,
    voiceVolume: 0.85,
    ambientEnabled: true,
    ambientVolume: 0.25,
    meetingVolume: 0.7,
    spatialEnabled: true,
    muted: new Set<string>(),
    focusEmployee: "",
  };

  get isUnlocked(): boolean {
    return this.unlocked;
  }

  get activeSpeaker(): SpeakerState | null {
    if (this.speaking && this.speaking.until > performance.now()) return this.speaking;
    return null;
  }

  async unlock(): Promise<void> {
    if (!this.ctx) {
      const Ctor = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.ctx = new Ctor();
      this.master = this.ctx.createGain();
      this.voiceBus = this.ctx.createGain();
      this.ambientBus = this.ctx.createGain();
      this.voiceBus.connect(this.master);
      this.ambientBus.connect(this.master);
      this.master.connect(this.ctx.destination);
      this.noise = makeNoiseBuffer(this.ctx, 2);
      this.applySettings();
    }
    if (this.ctx.state === "suspended") await this.ctx.resume();
    this.unlocked = true;
    this.applySettings();
    this.ensureAmbience();
  }

  suspend(): void {
    this.settings.enabled = false;
    this.stopCurrent();
    this.applySettings();
  }

  applySettings(): void {
    if (!this.master || !this.voiceBus || !this.ambientBus) return;
    this.master.gain.value = this.settings.enabled ? 1 : 0;
    this.voiceBus.gain.value = clamp(this.settings.voiceVolume, 0, 1);
    this.ambientBus.gain.value = this.settings.ambientEnabled ? clamp(this.settings.ambientVolume, 0, 1) : 0;
  }

  setListener(x: number, y: number, z: number, yaw: number): void {
    if (!this.ctx || !this.settings.spatialEnabled) return;
    const listener = this.ctx.listener;
    const fx = Math.sin(yaw);
    const fz = Math.cos(yaw);
    if (listener.positionX) {
      listener.positionX.value = x;
      listener.positionY.value = y;
      listener.positionZ.value = z;
      listener.forwardX.value = fx;
      listener.forwardY.value = 0;
      listener.forwardZ.value = fz;
      listener.upX.value = 0;
      listener.upY.value = 1;
      listener.upZ.value = 0;
    } else {
      // Deprecated fallback for older implementations.
      (listener as unknown as { setPosition: (x: number, y: number, z: number) => void }).setPosition(x, y, z);
      (listener as unknown as { setOrientation: (x: number, y: number, z: number, ux: number, uy: number, uz: number) => void }).setOrientation(fx, 0, fz, 0, 1, 0);
    }
  }

  syncEmployees(employees: Employee[]): void {
    if (!this.ctx || !this.voiceBus) return;
    const seen = new Set<string>();
    for (const employee of employees) {
      seen.add(employee.id);
      const panner = this.ensurePanner(employee.id);
      const x = employee.desk.x;
      const z = employee.desk.z;
      const y = 1.2;
      if (panner.positionX) {
        panner.positionX.value = x;
        panner.positionY.value = y;
        panner.positionZ.value = z;
      } else {
        (panner as unknown as { setPosition: (x: number, y: number, z: number) => void }).setPosition(x, y, z);
      }
    }
    for (const id of [...this.panners.keys()]) {
      if (!seen.has(id)) {
        this.panners.get(id)?.disconnect();
        this.gains.get(id)?.disconnect();
        this.panners.delete(id);
        this.gains.delete(id);
      }
    }
  }

  private ensurePanner(employeeId: string): PannerNode {
    if (!this.ctx || !this.voiceBus) throw new Error("audio not ready");
    const existing = this.panners.get(employeeId);
    if (existing) return existing;
    const panner = this.ctx.createPanner();
    panner.panningModel = "HRTF";
    panner.distanceModel = "inverse";
    panner.refDistance = 1.2;
    panner.maxDistance = 18;
    panner.rolloffFactor = 1.1;
    panner.coneInnerAngle = 360;
    const gain = this.ctx.createGain();
    gain.gain.value = 1;
    panner.connect(gain);
    gain.connect(this.voiceBus);
    this.panners.set(employeeId, panner);
    this.gains.set(employeeId, gain);
    return panner;
  }

  setEmployeePosition(employeeId: string, x: number, y: number, z: number): void {
    const panner = this.panners.get(employeeId);
    if (!panner) return;
    if (panner.positionX) {
      panner.positionX.value = x;
      panner.positionY.value = y;
      panner.positionZ.value = z;
    } else {
      (
        panner as unknown as { setPosition: (x: number, y: number, z: number) => void }
      ).setPosition(x, y, z);
    }
  }

  private isDuplicate(employeeId: string, text: string): boolean {
    const last = this.lastSpoken.get(employeeId);
    if (!last) return false;
    return last.text === text && Date.now() - last.at < 60_000;
  }

  private canPlayEmployee(employeeId: string): boolean {
    if (!this.settings.enabled || !this.unlocked) return false;
    if (this.settings.muted.has(employeeId)) return false;
    if (this.settings.focusEmployee && this.settings.focusEmployee !== employeeId) return false;
    return true;
  }

  async speak(employeeId: string, text: string): Promise<SpeechResponse | null> {
    if (!this.canPlayEmployee(employeeId)) return null;
    const clean = text.replace(/\s+/g, " ").trim();
    if (!clean) return null;
    if (this.isDuplicate(employeeId, clean)) return null;

    let result: SpeechResponse | null = null;
    // One serialized pipeline: synthesize then play each line to completion so
    // queued multi-turn conversations never cut each other off or reorder.
    this.queue = this.queue
      .then(async () => {
        if (!this.canPlayEmployee(employeeId)) return;
        if (this.isDuplicate(employeeId, clean)) return;
        let response: SpeechResponse;
        try {
          response = await api.speak(employeeId, clean.slice(0, 420));
        } catch {
          return; // TTS unavailable or not speakable: stay text-only.
        }
        this.lastSpoken.set(employeeId, { text: clean, at: Date.now() });
        result = response;
        this.onSpeakStart?.(employeeId, clean);
        await this.playClip(employeeId, response);
        // Small natural gap between consecutive speakers.
        await new Promise<void>((resolve) => window.setTimeout(resolve, 140));
      })
      .catch(() => undefined);
    await this.queue;
    return result;
  }

  private async playClip(employeeId: string, response: SpeechResponse): Promise<void> {
    if (!this.ctx || !this.voiceBus) return;
    if (!this.canPlayEmployee(employeeId)) return;
    await this.unlock();
    const url = response.clip.url;
    const buffer = await this.fetchBuffer(url);
    if (!buffer) return;
    if (!this.settings.enabled) return;
    this.stopCurrent();
    const source = this.ctx.createBufferSource();
    source.buffer = buffer;
    const gain = this.ctx.createGain();
    gain.gain.value = 1;
    source.connect(gain);
    if (this.settings.spatialEnabled) {
      gain.connect(this.ensurePanner(employeeId));
    } else {
      gain.connect(this.voiceBus);
    }
    this.currentSource = source;
    this.currentSpeaker = employeeId;
    this.speaking = { employeeId, until: performance.now() + buffer.duration * 1000, level: 1 };
    await new Promise<void>((resolve) => {
      let settled = false;
      const finish = () => {
        if (settled) return;
        settled = true;
        resolve();
      };
      source.onended = () => {
        if (this.currentSource === source) {
          this.currentSource = null;
          this.currentSpeaker = null;
          this.speaking = null;
        }
        finish();
      };
      // Safety net: never let a stuck node block the whole queue.
      window.setTimeout(finish, Math.max(800, buffer.duration * 1000 + 1200));
      source.start();
    });
  }

  private async fetchBuffer(url: string): Promise<AudioBuffer | null> {
    if (!this.ctx) return null;
    try {
      const res = await fetch(url);
      if (!res.ok) return null;
      const data = await res.arrayBuffer();
      return await this.ctx.decodeAudioData(data.slice(0));
    } catch {
      return null;
    }
  }

  stopCurrent(): void {
    if (this.currentSource) {
      try {
        this.currentSource.stop();
      } catch {
        /* already stopped */
      }
      this.currentSource = null;
    }
    this.currentSpeaker = null;
    this.speaking = null;
  }

  // ---------------------------------------------------------------- ambience
  private ensureAmbience(): void {
    if (this.ambientStarted || !this.ctx || !this.ambientBus) return;
    this.ambientStarted = true;
    this.startRoomTone();
    this.scheduleAmbience();
  }

  private startRoomTone(): void {
    if (!this.ctx || !this.ambientBus || !this.noise) return;
    // Soft HVAC/room noise: filtered brown-ish noise, very quiet.
    const source = this.ctx.createBufferSource();
    source.buffer = this.noise;
    source.loop = true;
    const filter = this.ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.value = 420;
    const gain = this.ctx.createGain();
    gain.gain.value = 0.035;
    source.connect(filter);
    filter.connect(gain);
    gain.connect(this.ambientBus);
    source.start();
  }

  private scheduleAmbience(): void {
    if (this.ambientTimer !== null) window.clearTimeout(this.ambientTimer);
    const tick = () => {
      if (this.unlocked && this.settings.enabled && this.settings.ambientEnabled) {
        this.playRandomAmbience();
      }
      const next = 1800 + Math.random() * 4200;
      this.ambientTimer = window.setTimeout(tick, next);
    };
    this.ambientTimer = window.setTimeout(tick, 1200);
  }

  private playRandomAmbience(): void {
    const roll = Math.random();
    if (roll < 0.35) this.playKeyboardBurst();
    else if (roll < 0.55) this.playMouseClick();
    else if (roll < 0.68) this.playChair();
    else if (roll < 0.8) this.playFootsteps();
    else if (roll < 0.9) this.playPrinter();
    else this.playCoffee();
  }

  private ambiencePan(): StereoPannerNode | GainNode {
    if (!this.ctx || !this.ambientBus) throw new Error("no ctx");
    if (this.ctx.createStereoPanner) {
      const p = this.ctx.createStereoPanner();
      p.pan.value = (Math.random() * 2 - 1) * 0.7;
      p.connect(this.ambientBus);
      return p;
    }
    return this.ambientBus;
  }

  private playKeyboardBurst(): void {
    if (!this.ctx) return;
    const count = 4 + Math.floor(Math.random() * 8);
    for (let i = 0; i < count; i += 1) {
      const t = this.ctx.currentTime + i * (0.05 + Math.random() * 0.09);
      this.click(t, 1200 + Math.random() * 1800, 0.012, 0.015);
    }
  }

  private playMouseClick(): void {
    if (!this.ctx) return;
    this.click(this.ctx.currentTime, 2200, 0.02, 0.01);
  }

  private click(time: number, freq: number, volume: number, duration: number): void {
    if (!this.ctx || !this.noise) return;
    const src = this.ctx.createBufferSource();
    src.buffer = this.noise;
    const filter = this.ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = freq;
    filter.Q.value = 6;
    const gain = this.ctx.createGain();
    gain.gain.setValueAtTime(0.0001, time);
    gain.gain.exponentialRampToValueAtTime(volume, time + 0.002);
    gain.gain.exponentialRampToValueAtTime(0.0001, time + duration);
    src.connect(filter);
    filter.connect(gain);
    gain.connect(this.ambiencePan());
    src.start(time);
    src.stop(time + duration + 0.02);
  }

  private playChair(): void {
    if (!this.ctx || !this.noise) return;
    const t = this.ctx.currentTime;
    const src = this.ctx.createBufferSource();
    src.buffer = this.noise;
    const filter = this.ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = 380;
    filter.Q.value = 2;
    const gain = this.ctx.createGain();
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(0.02, t + 0.03);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.25);
    src.connect(filter);
    filter.connect(gain);
    gain.connect(this.ambiencePan());
    src.start(t);
    src.stop(t + 0.3);
  }

  private playFootsteps(): void {
    if (!this.ctx) return;
    const steps = 2 + Math.floor(Math.random() * 3);
    for (let i = 0; i < steps; i += 1) {
      this.click(this.ctx.currentTime + i * 0.32, 180 + Math.random() * 60, 0.035, 0.04);
    }
  }

  private playPrinter(): void {
    if (!this.ctx || !this.noise) return;
    const t = this.ctx.currentTime;
    const src = this.ctx.createBufferSource();
    src.buffer = this.noise;
    const filter = this.ctx.createBiquadFilter();
    filter.type = "highpass";
    filter.frequency.value = 900;
    const gain = this.ctx.createGain();
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(0.01, t + 0.05);
    gain.gain.setValueAtTime(0.008, t + 0.5);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.9);
    src.connect(filter);
    filter.connect(gain);
    gain.connect(this.ambiencePan());
    src.start(t);
    src.stop(t + 1.0);
  }

  private playCoffee(): void {
    if (!this.ctx || !this.noise) return;
    const t = this.ctx.currentTime;
    const src = this.ctx.createBufferSource();
    src.buffer = this.noise;
    const filter = this.ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.value = 700;
    const gain = this.ctx.createGain();
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(0.018, t + 0.08);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + 1.2);
    src.connect(filter);
    filter.connect(gain);
    gain.connect(this.ambiencePan());
    src.start(t);
    src.stop(t + 1.3);
  }
}
