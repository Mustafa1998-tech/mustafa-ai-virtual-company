import * as THREE from "three";

function canvas(width: number, height: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const element = document.createElement("canvas");
  element.width = width;
  element.height = height;
  const context = element.getContext("2d");
  if (!context) throw new Error("Canvas 2D is unavailable");
  return [element, context];
}

function finish(element: HTMLCanvasElement, repeat?: [number, number]): THREE.CanvasTexture {
  const texture = new THREE.CanvasTexture(element);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  if (repeat) {
    texture.wrapS = THREE.RepeatWrapping;
    texture.wrapT = THREE.RepeatWrapping;
    texture.repeat.set(repeat[0], repeat[1]);
  }
  return texture;
}

let seeded = 1337;
function random(): number {
  seeded = (seeded * 16807) % 2147483647;
  return (seeded - 1) / 2147483646;
}

export function makeFloorTexture(): THREE.CanvasTexture {
  seeded = 1337;
  const [element, ctx] = canvas(1024, 1024);
  ctx.fillStyle = "#b8b2a8";
  ctx.fillRect(0, 0, 1024, 1024);

  const gradient = ctx.createLinearGradient(0, 0, 1024, 1024);
  gradient.addColorStop(0, "rgba(255,255,255,0.24)");
  gradient.addColorStop(0.45, "rgba(238,231,220,0.08)");
  gradient.addColorStop(1, "rgba(120,112,102,0.20)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 1024, 1024);

  for (let i = 0; i < 170; i += 1) {
    const x = random() * 1024;
    const y = random() * 1024;
    const radius = 40 + random() * 190;
    const cloud = ctx.createRadialGradient(x, y, 0, x, y, radius);
    const tone = random() > 0.45 ? "255,250,240" : "110,102,92";
    cloud.addColorStop(0, `rgba(${tone},${0.018 + random() * 0.035})`);
    cloud.addColorStop(1, `rgba(${tone},0)`);
    ctx.fillStyle = cloud;
    ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
  }

  ctx.strokeStyle = "rgba(104,96,87,0.13)";
  for (let i = 0; i < 18; i += 1) {
    ctx.lineWidth = 0.6 + random() * 1.5;
    ctx.beginPath();
    let x = random() * 1024;
    let y = random() * 1024;
    ctx.moveTo(x, y);
    for (let j = 0; j < 6; j += 1) {
      x += (random() - 0.5) * 170;
      y += (random() - 0.35) * 120;
      ctx.lineTo(x, y);
    }
    ctx.stroke();
  }

  ctx.strokeStyle = "rgba(92,84,76,0.16)";
  ctx.lineWidth = 2;
  for (let i = 0; i <= 1024; i += 256) {
    ctx.beginPath();
    ctx.moveTo(i, 0);
    ctx.lineTo(i, 1024);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, i);
    ctx.lineTo(1024, i);
    ctx.stroke();
  }
  return finish(element, [7, 5]);
}

export function makeWallTexture(): THREE.CanvasTexture {
  const [element, ctx] = canvas(512, 512);
  const gradient = ctx.createLinearGradient(0, 0, 0, 512);
  gradient.addColorStop(0, "#f2efe8");
  gradient.addColorStop(1, "#ded9cf");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 512, 512);
  ctx.strokeStyle = "rgba(120,112,100,0.12)";
  ctx.lineWidth = 1;
  for (let i = 0; i < 512; i += 128) {
    ctx.beginPath();
    ctx.moveTo(i, 0);
    ctx.lineTo(i, 512);
    ctx.stroke();
  }
  return finish(element, [2, 1]);
}

function drawHexLogo(ctx: CanvasRenderingContext2D, x: number, y: number, size: number): void {
  const gradient = ctx.createLinearGradient(x, y, x + size, y + size);
  gradient.addColorStop(0, "#4ce39c");
  gradient.addColorStop(0.55, "#1fbd70");
  gradient.addColorStop(1, "#0b8a51");
  ctx.save();
  ctx.translate(x + size / 2, y + size / 2);
  ctx.beginPath();
  const radius = size / 2;
  for (let i = 0; i < 6; i += 1) {
    const angle = (Math.PI / 3) * i - Math.PI / 2;
    const px = Math.cos(angle) * radius;
    const py = Math.sin(angle) * radius;
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
  ctx.closePath();
  ctx.lineWidth = size * 0.045;
  ctx.strokeStyle = gradient;
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(-radius * 0.55, radius * 0.45);
  ctx.lineTo(-radius * 0.55, -radius * 0.2);
  ctx.lineTo(-radius * 0.2, 0.05 * radius);
  ctx.lineTo(radius * 0.13, -radius * 0.2);
  ctx.lineTo(radius * 0.13, radius * 0.45);
  ctx.lineTo(radius * 0.45, radius * 0.62);
  ctx.strokeStyle = gradient;
  ctx.lineWidth = size * 0.1;
  ctx.lineJoin = "round";
  ctx.stroke();
  ctx.restore();
}

export function makeWallLogoTexture(): THREE.CanvasTexture {
  const [element, ctx] = canvas(1024, 512);
  ctx.clearRect(0, 0, 1024, 512);
  drawHexLogo(ctx, 442, 22, 140);
  ctx.textAlign = "center";
  ctx.fillStyle = "#f8fbf9";
  ctx.font = "600 92px Poppins, Arial, sans-serif";
  ctx.fillText("Mustafa AI", 512, 270);
  ctx.font = "500 78px Poppins, Arial, sans-serif";
  ctx.fillText("Virtual Company", 512, 370);
  return finish(element);
}

export function makeCoffeeSignTexture(): THREE.CanvasTexture {
  const [element, ctx] = canvas(512, 256);
  ctx.clearRect(0, 0, 512, 256);
  ctx.textAlign = "center";
  ctx.font = "500 108px Poppins, Arial, sans-serif";
  ctx.shadowColor = "rgba(255,214,166,0.9)";
  ctx.shadowBlur = 24;
  ctx.fillStyle = "#fff6e7";
  ctx.fillText("Coffee", 256, 146);
  ctx.shadowBlur = 0;
  ctx.fillStyle = "rgba(255,214,166,.55)";
  ctx.fillRect(160, 176, 192, 3);
  return finish(element);
}

export interface TvShowcaseData {
  title: string;
  slideTitle: string;
  slideContent: string;
  presenter: string;
  project: string;
  index: number;
  total: number;
  status: string;
  appUrl: string;
}

const TV_STATUS_LABELS: Record<string, string> = {
  draft: "مسودة",
  scheduled: "مجدول",
  ready: "جاهز",
  in_progress: "قيد العرض",
  completed: "مكتمل",
  failed: "فاشل",
  cancelled: "ملغى",
  awaiting_approval: "بانتظار الموافقة",
};

function wrapCanvasLines(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
  maxLines: number,
): string[] {
  const words = (text || "").replace(/\s+/g, " ").trim().split(" ").filter(Boolean);
  const lines: string[] = [];
  let current = "";
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (ctx.measureText(candidate).width > maxWidth && current) {
      lines.push(current);
      current = word;
      if (lines.length >= maxLines) return lines;
    } else {
      current = candidate;
    }
  }
  if (current && lines.length < maxLines) lines.push(current);
  return lines;
}

function drawTvBackdrop(ctx: CanvasRenderingContext2D): void {
  const gradient = ctx.createLinearGradient(0, 0, 1280, 720);
  gradient.addColorStop(0, "#041a36");
  gradient.addColorStop(0.55, "#0a3b74");
  gradient.addColorStop(1, "#0b2a55");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 1280, 720);

  const glow = ctx.createRadialGradient(980, 220, 20, 980, 220, 520);
  glow.addColorStop(0, "rgba(39,163,255,0.85)");
  glow.addColorStop(0.5, "rgba(21,104,220,0.32)");
  glow.addColorStop(1, "rgba(8,35,79,0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, 1280, 720);

  ctx.strokeStyle = "rgba(66,183,255,0.55)";
  ctx.lineWidth = 4;
  for (let i = 0; i < 7; i += 1) {
    ctx.beginPath();
    const offset = i * 46;
    ctx.moveTo(760 + offset, 690);
    ctx.bezierCurveTo(720 + offset, 480, 980 + offset, 430, 900 + offset, 260);
    ctx.stroke();
  }

  ctx.fillStyle = "rgba(255,255,255,0.13)";
  for (let i = 0; i < 13; i += 1) {
    ctx.beginPath();
    ctx.arc(930 + ((i * 71) % 290), 120 + ((i * 53) % 500), 2.2, 0, Math.PI * 2);
    ctx.fill();
  }
}

function drawTvIdle(ctx: CanvasRenderingContext2D): void {
  drawTvBackdrop(ctx);
  ctx.direction = "ltr";
  ctx.textAlign = "left";
  ctx.fillStyle = "#ffffff";
  ctx.font = "600 86px Poppins, Arial, sans-serif";
  ctx.fillText("Innovation", 80, 320);
  ctx.fillStyle = "rgba(255,255,255,0.82)";
  ctx.font = "400 70px Poppins, Arial, sans-serif";
  ctx.fillText("Together", 80, 412);
  ctx.fillStyle = "#33b3ff";
  ctx.fillRect(84, 448, 190, 7);
}

function drawTvShowcase(ctx: CanvasRenderingContext2D, data: TvShowcaseData): void {
  drawTvBackdrop(ctx);
  ctx.direction = "rtl";
  ctx.textAlign = "right";

  // Header: company + live status.
  ctx.fillStyle = "rgba(255,255,255,0.72)";
  ctx.font = "500 24px Tajawal, Arial, sans-serif";
  ctx.fillText("Mustafa AI Virtual Company", 1200, 62);
  const status = TV_STATUS_LABELS[data.status] || data.status;
  ctx.fillStyle = data.status === "in_progress" ? "#2eea86" : "#ffc861";
  ctx.font = "600 24px Tajawal, Arial, sans-serif";
  ctx.fillText(status, 120, 62);

  // Slide title.
  ctx.fillStyle = "#ffffff";
  ctx.font = "700 48px Tajawal, Arial, sans-serif";
  const titleLines = wrapCanvasLines(ctx, data.slideTitle || data.title, 1120, 2);
  let y = 140;
  for (const line of titleLines) {
    ctx.fillText(line, 1200, y);
    y += 58;
  }
  ctx.fillStyle = "#33b3ff";
  ctx.fillRect(1010, y, 190, 6);
  y += 46;

  // Slide content.
  ctx.fillStyle = "rgba(255,255,255,0.9)";
  ctx.font = "400 26px Tajawal, Arial, sans-serif";
  const contentLines = wrapCanvasLines(ctx, data.slideContent, 1120, 12);
  for (const line of contentLines) {
    ctx.fillText(line, 1200, y);
    y += 36;
  }

  // Footer: presenter is the real owner of the presentation.
  ctx.fillStyle = "rgba(255,255,255,0.78)";
  ctx.font = "500 24px Tajawal, Arial, sans-serif";
  const slideLabel = data.total ? `شريحة ${data.index + 1} من ${data.total}` : "شريحة واحدة";
  ctx.fillText(`يقدّم: ${data.presenter || "—"}`, 1200, 668);
  ctx.fillStyle = "rgba(255,255,255,0.6)";
  ctx.fillText(slideLabel, 120, 668);
  if (data.project) {
    ctx.fillStyle = "rgba(255,255,255,0.6)";
    ctx.fillText(data.project, 640, 668);
  }
  const progress = data.total ? (data.index + 1) / data.total : 1;
  ctx.fillStyle = "rgba(255,255,255,0.16)";
  ctx.fillRect(120, 690, 1080, 6);
  ctx.fillStyle = "#2eea86";
  ctx.fillRect(1200 - 1080 * progress, 690, 1080 * progress, 6);
}

export function makeShowcaseTexture(): {
  texture: THREE.CanvasTexture;
  update: (data: TvShowcaseData | null) => void;
} {
  const [element, ctx] = canvas(1280, 720);
  const texture = finish(element);
  const update = (data: TvShowcaseData | null): void => {
    if (data) {
      drawTvShowcase(ctx, data);
    } else {
      drawTvIdle(ctx);
    }
    texture.needsUpdate = true;
  };
  update(null);
  return { texture, update };
}

export function makeScreenTexture(kind: "code" | "dashboard" | "terminal" | "qa"): THREE.CanvasTexture {
  const [element, ctx] = canvas(768, 432);
  ctx.fillStyle = "#07111f";
  ctx.fillRect(0, 0, 768, 432);
  if (kind === "dashboard") {
    const gradient = ctx.createLinearGradient(0, 0, 768, 0);
    gradient.addColorStop(0, "#0c1d33");
    gradient.addColorStop(1, "#071521");
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, 768, 432);
    ctx.fillStyle = "#122c47";
    ctx.fillRect(26, 26, 716, 60);
    ctx.fillStyle = "#35e08d";
    ctx.fillRect(46, 48, 160, 14);
    const colors = ["#1f9df5", "#35e08d", "#f5b942", "#e15b6a"];
    for (let i = 0; i < 4; i += 1) {
      ctx.fillStyle = "rgba(255,255,255,0.06)";
      ctx.fillRect(26 + i * 182, 112, 160, 120);
      ctx.fillStyle = colors[i];
      ctx.fillRect(42 + i * 182, 130, 60, 8);
      ctx.fillStyle = "rgba(255,255,255,0.85)";
      ctx.font = "600 38px Poppins, Arial";
      ctx.fillText(`${[12, 48, 31, 7][i]}`, 42 + i * 182, 196);
    }
    ctx.strokeStyle = "#2adf8d";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(30, 366);
    for (let i = 0; i < 18; i += 1) {
      ctx.lineTo(30 + i * 39, 366 - Math.abs(Math.sin(i * 0.7)) * 70 - 6);
    }
    ctx.stroke();
    ctx.fillStyle = "rgba(255,255,255,0.14)";
    ctx.fillRect(26, 262, 716, 1);
  } else if (kind === "terminal") {
    ctx.fillStyle = "#050d14";
    ctx.fillRect(0, 0, 768, 432);
    ctx.fillStyle = "#24d67f";
    ctx.font = "20px Consolas, monospace";
    const lines = [
      "$ pytest -q",
      "................ 16 passed",
      "$ ollama list",
      "qwen2.5:7b  4.7 GB",
      "qwen2.5:3b  1.9 GB",
      "server ready on 127.0.0.1:8000",
    ];
    lines.forEach((line, index) => ctx.fillText(line, 28, 70 + index * 48));
  } else if (kind === "qa") {
    ctx.fillStyle = "#08131c";
    ctx.fillRect(0, 0, 768, 432);
    const bars = [0.82, 0.55, 0.72];
    bars.forEach((bar, index) => {
      ctx.fillStyle = "rgba(255,255,255,0.05)";
      ctx.fillRect(48, 56 + index * 104, 660, 74);
      ctx.fillStyle = ["#2adf8d", "#4aa8ff", "#f0b13c"][index];
      ctx.fillRect(48, 56 + index * 104, 660 * bar, 8);
      ctx.fillStyle = "rgba(255,255,255,0.8)";
      ctx.font = "22px Consolas, monospace";
      ctx.fillText(["api.health  OK", "api.tasks   OK", "api.models  OK"][index], 70, 104 + index * 104);
    });
  } else {
    const lines = [
      "from fastapi import APIRouter",
      "",
      "router = APIRouter()",
      "",
      "@router.get('/health')",
      "async def health():",
      "    return {'status': 'ok'}",
      "",
      "class AgentRunner:",
      "    async def run(self, task):",
      "        ...",
    ];
    const colors = ["#79c9ff", "#c8d6e5", "#f0b13c", "#c8d6e5", "#35e08d", "#c8d6e5"];
    ctx.font = "19px Consolas, monospace";
    lines.forEach((line, index) => {
      ctx.fillStyle = colors[index % colors.length];
      ctx.fillText(`${index + 1}`.padStart(2, " "), 24, 62 + index * 30);
      ctx.fillStyle = colors[index % colors.length];
      ctx.fillText(line, 62, 62 + index * 30);
    });
  }
  ctx.fillStyle = "rgba(255,255,255,0.05)";
  ctx.fillRect(0, 0, 768, 42);
  for (let i = 0; i < 3; i += 1) {
    ctx.beginPath();
    ctx.fillStyle = ["#ff6b6b", "#ffd166", "#4cd97b"][i];
    ctx.arc(24 + i * 22, 21, 6, 0, Math.PI * 2);
    ctx.fill();
  }
  return finish(element);
}

export function makeOutdoorTexture(): THREE.CanvasTexture {
  const [element, ctx] = canvas(1024, 512);
  const sky = ctx.createLinearGradient(0, 0, 0, 512);
  sky.addColorStop(0, "#dcebf0");
  sky.addColorStop(0.45, "#c4d7cc");
  sky.addColorStop(1, "#8eaa8a");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, 1024, 512);

  seeded = 42;
  for (let i = 0; i < 28; i += 1) {
    const x = random() * 1024;
    const y = 110 + random() * 300;
    const radius = 35 + random() * 90;
    const leaf = ctx.createRadialGradient(x, y, 0, x, y, radius);
    leaf.addColorStop(0, `rgba(${60 + random() * 30},${110 + random() * 40},${64 + random() * 30},0.75)`);
    leaf.addColorStop(1, "rgba(70,120,72,0)");
    ctx.fillStyle = leaf;
    ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
  }
  ctx.fillStyle = "rgba(255,255,255,0.18)";
  ctx.fillRect(0, 0, 1024, 90);
  return finish(element);
}

export function makeArtTexture(seed: number): THREE.CanvasTexture {
  const [element, ctx] = canvas(512, 640);
  seeded = seed;
  ctx.fillStyle = "#e9e3d8";
  ctx.fillRect(0, 0, 512, 640);
  const palette = [
    ["#2f5d4a", "#c8a56a", "#8a9c8d"],
    ["#1f3b52", "#d7b98d", "#8b6f52"],
    ["#4a5b45", "#d2c2a5", "#a87452"],
  ][seed % 3];
  for (let i = 0; i < 8; i += 1) {
    ctx.fillStyle = palette[i % palette.length];
    ctx.globalAlpha = 0.55 + random() * 0.4;
    ctx.beginPath();
    const x = random() * 400 + 40;
    const y = random() * 500 + 60;
    const radius = 40 + random() * 130;
    ctx.ellipse(x, y, radius, radius * (0.4 + random() * 0.7), random() * 3, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  return finish(element);
}

export function makeWoodTexture(tone: "oak" | "walnut" = "oak"): THREE.CanvasTexture {
  seeded = tone === "oak" ? 8128 : 4331;
  const [element, ctx] = canvas(1024, 512);
  const base = tone === "oak" ? "#b98a58" : "#6d4a31";
  const light = tone === "oak" ? "#d2a771" : "#8a6143";
  const dark = tone === "oak" ? "#966a3f" : "#4c3121";
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, 1024, 512);
  for (let i = 0; i < 90; i += 1) {
    const y = random() * 512;
    const amplitude = 2 + random() * 7;
    const frequency = 0.004 + random() * 0.012;
    ctx.strokeStyle = random() > 0.5 ? light : dark;
    ctx.globalAlpha = 0.07 + random() * 0.16;
    ctx.lineWidth = 0.6 + random() * 2.6;
    ctx.beginPath();
    for (let x = 0; x <= 1024; x += 12) {
      const py = y + Math.sin(x * frequency + i) * amplitude + Math.sin(x * frequency * 2.7) * amplitude * 0.35;
      if (x === 0) ctx.moveTo(x, py);
      else ctx.lineTo(x, py);
    }
    ctx.stroke();
  }
  ctx.globalAlpha = 0.12;
  for (let i = 0; i < 6; i += 1) {
    const x = random() * 1024;
    ctx.strokeStyle = dark;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.ellipse(x, 256, 5 + random() * 10, 40 + random() * 120, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  return finish(element, [2, 1]);
}

export function makeFabricTexture(): THREE.CanvasTexture {
  seeded = 9021;
  const [element, ctx] = canvas(256, 256);
  ctx.fillStyle = "#39424a";
  ctx.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 5200; i += 1) {
    const value = 42 + Math.floor(random() * 34);
    ctx.fillStyle = `rgba(${value},${value + 6},${value + 10},0.35)`;
    ctx.fillRect(random() * 256, random() * 256, 1.2, 1.2);
  }
  ctx.strokeStyle = "rgba(255,255,255,0.045)";
  ctx.lineWidth = 0.7;
  for (let i = 0; i < 256; i += 5) {
    ctx.beginPath();
    ctx.moveTo(i, 0);
    ctx.lineTo(i, 256);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, i);
    ctx.lineTo(256, i);
    ctx.stroke();
  }
  return finish(element, [3, 3]);
}

export function makeMarbleTexture(): THREE.CanvasTexture {
  seeded = 611;
  const [element, ctx] = canvas(1024, 512);
  ctx.fillStyle = "#f2efe8";
  ctx.fillRect(0, 0, 1024, 512);
  for (let i = 0; i < 22; i += 1) {
    ctx.strokeStyle = `rgba(${116 + random() * 40},${120 + random() * 40},${118 + random() * 40},${0.06 + random() * 0.12})`;
    ctx.lineWidth = 0.8 + random() * 3.4;
    ctx.beginPath();
    let x = random() * 200 - 100;
    let y = random() * 512;
    ctx.moveTo(x, y);
    for (let j = 0; j < 7; j += 1) {
      x += 120 + random() * 180;
      y += (random() - 0.5) * 110;
      ctx.lineTo(x, y);
    }
    ctx.stroke();
  }
  return finish(element);
}

export function makeRugTexture(): THREE.CanvasTexture {
  const [element, ctx] = canvas(512, 512);
  ctx.fillStyle = "#c9c2b4";
  ctx.fillRect(0, 0, 512, 512);
  ctx.strokeStyle = "rgba(120,110,96,0.35)";
  ctx.lineWidth = 2;
  for (let i = 0; i < 16; i += 1) {
    ctx.beginPath();
    ctx.moveTo(30 + i * 28, 20);
    ctx.lineTo(30 + i * 28, 492);
    ctx.stroke();
  }
  for (let i = 0; i < 16; i += 1) {
    ctx.beginPath();
    ctx.moveTo(20, 30 + i * 28);
    ctx.lineTo(492, 30 + i * 28);
    ctx.stroke();
  }
  ctx.strokeStyle = "rgba(255,255,255,0.25)";
  ctx.lineWidth = 5;
  ctx.strokeRect(12, 12, 488, 488);
  return finish(element);
}
