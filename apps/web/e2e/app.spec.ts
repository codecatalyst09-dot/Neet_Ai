import { expect, test, type Page } from "@playwright/test";

const STUDENT = { email: process.env.STUDENT_EMAIL ?? "student@neet.ai", password: process.env.STUDENT_PASSWORD ?? "student123" };
const ADMIN = { email: process.env.ADMIN_EMAIL ?? "admin@neet.ai", password: process.env.ADMIN_PASSWORD ?? "admin123" };
const shots = process.env.E2E_SHOTS;

const problems: string[] = [];
test.beforeEach(({ page }) => {
  problems.length = 0;
  page.on("pageerror", (e) => problems.push(`${page.url()}: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && !/status of (401|409|415|422)|ERR_INTERNET_DISCONNECTED/.test(m.text()) && problems.push(`${page.url()}: ${m.text()}`));
});
test.afterEach(() => expect(problems).toEqual([]));

async function signIn(page: Page, who: typeof STUDENT, to: RegExp) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(who.email);
  await page.getByLabel("Password").fill(who.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(to);
}
async function shot(page: Page, name: string) {
  await page.waitForLoadState("networkidle").catch(() => {});
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
}
const noSidewaysScroll = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), page.url()).toBeLessThanOrEqual(0);

test("a visitor must sign in, and a wrong password is explained", async ({ page }) => {
  await page.goto("/progress");
  await page.waitForURL(/\/login\?next=%2Fprogress/);
  await page.getByLabel("Email").fill(STUDENT.email);
  await page.getByLabel("Password").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("form").getByRole("alert")).toBeVisible();
  await shot(page, "login");
  await page.getByLabel("Password").fill(STUDENT.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/\/progress$/);
});

test("full mock: build, answer, lose the connection, reload, submit, review", async ({ page, context }) => {
  await signIn(page, STUDENT, /dashboard/);
  await shot(page, "dashboard-first");
  await page.getByRole("link", { name: "New test" }).click();
  await shot(page, "builder");
  await page.getByRole("button", { name: "Create test" }).click();
  await page.waitForURL(/\/tests\/[0-9a-f-]{36}/);
  for (const s of ["Physics 45", "Chemistry 45", "Biology 90"]) await expect(page.getByText(s, { exact: true })).toBeVisible();
  await shot(page, "test-overview");
  await page.getByRole("button", { name: "Start the test" }).click();
  await page.waitForURL(/\/exam\//);
  await expect(page.getByRole("heading", { name: /Question 1 of 180/ })).toBeVisible();
  await expect(page.getByRole("timer")).toHaveText(/2:59:|3:00:00/);
  await shot(page, "exam");

  const option = (l: string) => page.getByRole("radiogroup", { name: "Options" }).getByRole("radio").nth("ABCD".indexOf(l));
  await option("B").click();
  await page.getByRole("button", { name: "Save and next" }).click();
  await page.keyboard.press("3");
  await page.keyboard.press("m");
  await expect(page.getByText("Saved")).toBeVisible();

  await context.setOffline(true);
  await page.keyboard.press("n");
  await page.keyboard.press("1");
  await expect(page.getByText(/Offline, 1 kept/)).toBeVisible();
  await shot(page, "exam-offline");
  await context.setOffline(false);
  await expect(page.getByText("Saved")).toBeVisible({ timeout: 20_000 });
  await page.reload();
  await expect(page.getByRole("heading", { name: /Question 3 of 180/ })).toBeVisible();
  await expect(option("A")).toBeChecked();
  await page.keyboard.press("p");
  await expect(option("C")).toBeChecked();
  await expect(page.locator("main").getByText("Marked", { exact: true })).toBeVisible();

  for (const s of ["Physics", "Chemistry", "Biology"]) {
    await page.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: s }).click();
    for (let i = 0; i < 12; i++) {
      if (i % 4 !== 3) await page.keyboard.press(String((i % 4) + 1));
      await page.keyboard.press("n");
    }
  }
  await shot(page, "exam-later");
  await page.getByRole("button", { name: "Submit", exact: true }).click();
  await shot(page, "exam-submit");
  await page.getByRole("button", { name: "Submit test" }).click();
  await page.waitForURL(/\/results\//);
  await expect(page.getByText("/ 720")).toBeVisible();
  await shot(page, "result");
  await page.getByRole("radio", { name: /^Questions/ }).click();
  await expect(page.getByRole("article").first()).toBeVisible();
  await shot(page, "result-questions");
  await page.goBack();
});

test("chapter test, papers, progress, syllabus and settings", async ({ page }) => {
  await signIn(page, STUDENT, /dashboard/);
  await shot(page, "dashboard");
  await page.goto("/tests/new?kind=chapter");
  await page.getByPlaceholder("Find a chapter").fill("thermo");
  await page.getByRole("checkbox").first().check();
  await page.getByLabel("Number of questions").fill("5");
  await shot(page, "builder-chapter");
  await page.getByRole("button", { name: "Create test" }).click();
  await page.waitForURL(/\/tests\/[0-9a-f-]{36}/);
  await page.goto("/papers");
  await expect(page.getByRole("button", { name: /^Open NEET 2026/ }).first()).toBeVisible();
  await shot(page, "papers");
  await page.goto("/progress");
  await expect(page.getByRole("heading", { name: "Chapters", exact: true })).toBeVisible();
  await shot(page, "progress");
  await page.goto("/syllabus");
  await page.locator("summary").first().click();
  await shot(page, "syllabus");
  await page.goto("/tests");
  await shot(page, "tests");
  await page.goto("/settings");
  await page.getByLabel("Target score").fill("900");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Enter a score from 0 to 720")).toBeVisible();
  await shot(page, "settings");
});

test("a student cannot open the admin area", async ({ page }) => {
  await signIn(page, STUDENT, /dashboard/);
  await page.goto("/admin/questions");
  await expect(page.getByText("This area is for administrators")).toBeVisible();
});

test("administrator: every page, filters and the editor", async ({ page }) => {
  await signIn(page, ADMIN, /admin/);
  await expect(page.getByText("Questions in the bank")).toBeVisible();
  await shot(page, "admin");
  await page.goto("/admin/documents");
  await shot(page, "admin-documents");
  await page.getByRole("radio", { name: "Imports" }).click();
  await expect(page.getByRole("listitem").getByText("Done").first()).toBeVisible();
  await shot(page, "admin-imports");
  await page.goto("/admin/questions?issue=unverified");
  await expect(page.getByRole("button", { name: /^Edit/ }).first()).toBeVisible();
  await shot(page, "admin-questions");
  await page.getByRole("button", { name: /^Edit/ }).first().click();
  await expect(page.getByRole("button", { name: "Save changes" })).toBeDisabled();
  await shot(page, "admin-editor");
  for (const p of ["syllabus", "ai", "users", "audit"]) {
    await page.goto(`/admin/${p}`);
    await expect(page.locator("main h1")).toBeVisible();
    await expect(page.getByText("Loading", { exact: true })).toHaveCount(0);
    await shot(page, `admin-${p}`);
  }
});

test("administrator: a damaged upload fails with a reason and can be retried", async ({ page }) => {
  await signIn(page, ADMIN, /admin/);
  await page.goto("/admin/documents");
  const { long_jobs } = await (await page.request.get("/api/admin/features")).json();
  if (!long_jobs) { // the hosted copy: nothing on this page may offer an import
    await expect(page.getByText("This website can't import PDFs")).toBeVisible();
    await expect(page.getByRole("button", { name: /import/i })).toHaveCount(0);
    return;
  }
  const files = page.getByLabel("PDF files");
  await files.setInputFiles({ name: "notes.pdf", mimeType: "application/pdf", buffer: Buffer.from("this is not a PDF") });
  await page.getByLabel(/I have permission/).check();
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.locator("form").getByRole("alert")).toContainText(/PDF/);
  await shot(page, "admin-upload-refused");
});

test("phone size and dark theme", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await noSidewaysScroll(page);
  await shot(page, "m-landing");
  await signIn(page, STUDENT, /dashboard/);
  for (const p of ["/dashboard", "/tests", "/tests/new", "/papers", "/progress", "/pattern", "/syllabus", "/settings", "/assistant"]) {
    await page.goto(p);
    await expect(page.locator("main h1")).toBeVisible();
    await page.waitForLoadState("networkidle");
    await noSidewaysScroll(page);
    await shot(page, `m${p.replaceAll("/", "-")}`);
  }
  await page.goto("/tests/new?kind=chapter");
  await page.getByRole("checkbox").first().check();
  await page.getByLabel("Number of questions").fill("5");
  await page.getByRole("button", { name: "Create test" }).click();
  await page.waitForURL(/\/tests\/[0-9a-f-]{36}/);
  await page.getByRole("button", { name: "Start the test" }).click();
  await page.waitForURL(/\/exam\//);
  await expect(page.getByRole("timer")).toBeVisible();
  await noSidewaysScroll(page);
  for (const b of await page.locator("footer button:visible").all()) {
    const box = (await b.boundingBox())!;
    expect(box.x + box.width, "a footer button is cut off").toBeLessThanOrEqual(await page.evaluate(() => document.documentElement.clientWidth));
  }
  await shot(page, "m-exam");
  await page.getByRole("button", { name: "Question palette" }).click();
  await shot(page, "m-exam-palette");
  await page.getByRole("button", { name: "Submit", exact: true }).click();
  await page.getByRole("button", { name: "Submit test" }).click();
  await page.waitForURL(/\/results\//);
  await expect(page.getByText("/ 20", { exact: false }).first()).toBeVisible();
  await noSidewaysScroll(page);
  await shot(page, "m-result");

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/settings");
  await page.getByRole("radio", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  for (const p of ["/", "/dashboard", "/progress", "/papers"]) {
    await page.goto(p);
    await shot(page, `d${p.replaceAll("/", "-")}`);
  }
});
