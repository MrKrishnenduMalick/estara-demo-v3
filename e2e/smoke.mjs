// End-to-end smoke test: drives the built website against a running API, at desktop and phone
// width. Usage: WEB=http://localhost:3000 node e2e/smoke.mjs   (needs the "playwright" package)
import { createRequire } from "node:module";

// CommonJS require so a globally installed playwright (NODE_PATH) also works.
const { chromium, devices } = createRequire(import.meta.url)("playwright");

const WEB = (process.env.WEB || "http://localhost:3000").replace(/\/$/, "");
const PASSWORD = process.env.DEMO_PASSWORD || "EstaraDemo2026!";
const results = [];
const check = async (name, fn) => {
  const t = Date.now();
  try { await fn(); results.push({ name, ok: true, ms: Date.now() - t }); }
  catch (e) { results.push({ name, ok: false, ms: Date.now() - t, error: String(e.message || e).split("\n")[0] }); }
};
const expect = (cond, msg) => { if (!cond) throw new Error(msg); };

const browser = await chromium.launch();
// Each run is a different buyer (own number): the same name and number would be recognised
// as the same returning buyer, which is ESTARA's cross-call memory working as intended.
for (const [label, opts, phone] of [["desktop", { viewport: { width: 1360, height: 900 } }, "9000000001"], ["phone", devices["iPhone 13"], "9000000002"]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const noOverflow = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), "page scrolls sideways");

  await check(`${label}: home shows the live property count`, async () => {
    await page.goto(`${WEB}/`);
    await page.getByText(/fictional properties in \d+ cities/).waitFor({ timeout: 15000 });
    await noOverflow();
  });
  await check(`${label}: property search filters by city`, async () => {
    await page.goto(`${WEB}/properties/?country=India&city=Kolkata`);
    await page.getByText(/\d+ properties/).first().waitFor();
    const where = await page.locator(".prop .body .small.muted").first().textContent();
    expect(where.includes("Kolkata"), `first card is not in Kolkata: ${where}`);
    await noOverflow();
  });
  await check(`${label}: property detail shows facts and the demo notice`, async () => {
    await page.goto(`${WEB}/property/?code=EST-IN-KOL-0001`);
    await page.getByRole("heading", { name: "Facts" }).waitFor();
    await page.getByText(/not a real property or offer/).waitFor();
  });
  await check(`${label}: simulated call recommends and books a visit request`, async () => {
    await page.goto(`${WEB}/talk/`);
    await page.getByRole("button", { name: "Start simulated call" }).click();
    await page.locator(".bubble.agent").first().waitFor();
    const say = async (t) => {
      const n = await page.locator(".bubble.agent").count();
      await page.fill("#msg", t);
      await page.getByRole("button", { name: "Send" }).click();
      await page.locator(".bubble.agent").nth(n).waitFor({ timeout: 15000 });
      return page.locator(".bubble.agent").nth(n).textContent();
    };
    const rec = await say("I want to buy a 2 BHK in Kolkata, budget 90 lakh");
    expect(/lakh|crore/.test(rec), `no priced recommendation: ${rec}`);
    await say("Yes, I'd like to visit the first one");
    const slots = await say(`My name is Test Buyer, my number is ${phone}`);
    expect(/1\)/.test(slots), `no slots offered: ${slots}`);
    const booked = await say("The first slot please");
    expect(/team will confirm/i.test(booked), `visit not requested: ${booked}`);
  });
  await check(`${label}: manager signs in and every dashboard page loads`, async () => {
    await page.goto(`${WEB}/login/`);
    await page.getByRole("button", { name: "Use sales manager" }).click();
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.waitForURL("**/app/");
    for (const p of ["leads", "pipeline", "tasks", "visits", "calls", "properties", "compare", "analytics", "team", "agent", "integrations", "knowledge", "tools", "imports", "settings"]) {
      await page.goto(`${WEB}/app/${p}/`);
      await page.locator("h1").first().waitFor();
      await page.waitForLoadState("networkidle");
      expect(await page.locator(".notice.bad").count() === 0, `/app/${p}/ shows an error`);
      await noOverflow();
    }
  });
  await check(`${label}: the visitor's call reached the dashboard and a visit can be confirmed`, async () => {
    await page.goto(`${WEB}/app/leads/?q=Test%20Buyer`);
    await page.getByRole("link", { name: "Test Buyer" }).first().click();
    await page.getByRole("heading", { name: "Site visits" }).waitFor();
    const confirm = page.getByRole("button", { name: "Confirm" }).first();
    await confirm.click();
    await page.locator(".badge", { hasText: "scheduled" }).first().waitFor();
  });
  await check(`${label}: sales agent does not see admin-only pages`, async () => {
    await page.evaluate(() => localStorage.clear());
    await page.goto(`${WEB}/login/`);
    await page.fill("#email", "agent@estara-demo.com");
    await page.fill("#password", PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.waitForURL("**/app/");
    expect(await page.getByRole("link", { name: "Import data" }).count() === 0, "agent sees Import data");
  });
  await check(`${label}: no script errors`, async () => expect(errors.length === 0, errors.join(" | ")));
  await ctx.close();
}
await browser.close();
for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name} (${r.ms} ms)${r.error ? `\n      ${r.error}` : ""}`);
const failed = results.filter((r) => !r.ok).length;
console.log(`\n${results.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
