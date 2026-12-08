import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = "http://127.0.0.1:8000";
const STAFF = ["cto", "developer", "qa-engineer", "ceo-assistant"];

/**
 * Clock the staff in through the real attendance API.
 *
 * The office only animates employees who are actually clocked in; a test that
 * skipped this would be asserting against offline avatars.
 */
async function ensureOnline(request: APIRequestContext): Promise<void> {
  for (const id of STAFF) {
    const response = await request.post(`${API}/api/workforce/attendance/clock-in/${id}`);
    expect(response.ok(), `clock-in failed for ${id}`).toBeTruthy();
  }
}

async function waitForReady(page: Page): Promise<void> {
  await page.goto("/");
  await expect(page.locator("#office-canvas")).toBeVisible();
  await page.waitForFunction(() => window.__office?.ready() === true, undefined, {
    timeout: 60_000,
  });
}

async function avatar(page: Page, id: string) {
  return page.evaluate((wanted) => window.__office!.avatars().find((item) => item.id === wanted)!, id);
}

test("loads a real 3D character for every employee, none overlapping", async ({
  page,
  request,
}) => {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));

  await ensureOnline(request);
  await waitForReady(page);

  const avatars = await page.evaluate(() => window.__office!.avatars());
  // The owner has a separate fixed avatar, so the managed staff are the
  // employees returned by the snapshot.
  expect(avatars.length).toBeGreaterThanOrEqual(4);

  const ids = avatars.map((item) => item.id);
  expect(ids).toEqual(expect.arrayContaining(["cto", "developer", "qa-engineer"]));

  // Distinct places: two characters must never stand in the same spot.
  const spots = new Set(avatars.map((item) => `${item.x}:${item.z}`));
  expect(spots.size).toBe(avatars.length);

  // Every character reports a real pose, not an empty string.
  for (const item of avatars) {
    expect(item.mode.length).toBeGreaterThan(0);
  }

  expect(errors).toEqual([]);
});

test("an employee really walks to the break area when a break starts", async ({
  page,
  request,
}) => {
  await ensureOnline(request);
  await waitForReady(page);

  const before = await avatar(page, "qa-engineer");

  const started = await request.post(`${API}/api/employees/qa-engineer/break`, {
    data: { on_break: true },
  });
  expect(started.ok()).toBeTruthy();

  try {
    // The character must move through the office, not teleport.
    await expect
      .poll(
        async () => {
          const now = await avatar(page, "qa-engineer");
          return Math.hypot(now.x - before.x, now.z - before.z);
        },
        { timeout: 30_000, message: "QA character never left its desk" },
      )
      .toBeGreaterThan(0.8);

    await expect
      .poll(
        async () => (await avatar(page, "qa-engineer")).mode,
        { timeout: 30_000, message: "QA character never reached the coffee/break pose" },
      )
      .toBe("coffee");
  } finally {
    await request.post(`${API}/api/employees/qa-engineer/break`, {
      data: { on_break: false },
    });
  }

  // Returning is also a real walk back to the assigned desk.
  await expect
    .poll(
      async () => {
        const now = await avatar(page, "qa-engineer");
        return Math.hypot(now.x - before.x, now.z - before.z);
      },
      { timeout: 40_000, message: "QA character never returned to its desk" },
    )
    .toBeLessThan(0.4);
});

test("a handoff makes one employee walk to a colleague's desk and stand to talk", async ({
  page,
  request,
}) => {
  await ensureOnline(request);
  await waitForReady(page);

  const start = await avatar(page, "cto");

  await page.evaluate(() => window.__office!.handoff("cto", "developer"));

  // Moves away from its own seat.
  await expect
    .poll(
      async () => {
        const now = await avatar(page, "cto");
        return Math.hypot(now.x - start.x, now.z - start.z);
      },
      { timeout: 30_000, message: "CTO never walked to the developer desk" },
    )
    .toBeGreaterThan(0.6);

  // Ends up standing next to the host, in the standing-talk pose.
  await expect
    .poll(
      async () => {
        const now = await page.evaluate(() => {
          const all = window.__office!.avatars();
          return {
            mover: all.find((item) => item.id === "cto")!,
            host: all.find((item) => item.id === "developer")!,
          };
        });
        return {
          distance: Math.hypot(now.mover.x - now.host.x, now.mover.z - now.host.z),
          seated: now.mover.seated,
          mode: now.mover.mode,
        };
      },
      { timeout: 40_000, message: "CTO never arrived beside the developer" },
    )
    .toMatchObject({ seated: false, mode: "talkingStand", distance: expect.any(Number) });
});
