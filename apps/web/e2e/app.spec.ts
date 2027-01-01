import { expect, test, type Page } from "@playwright/test";

const STUDENT = { email: process.env.STUDENT_EMAIL ?? "student@neet.ai", password: process.env.STUDENT_PASSWORD ?? "student123" };
const ADMIN = { email: process.env.ADMIN_EMAIL ?? "admin@neet.ai", password: process.env.ADMIN_PASSWORD ?? "admin123" };
const shots = process.env.E2E_SHOTS;

const problems: string[] = [];
test.beforeEach(({ page }) => {
  problems.length = 0;
  page.on("pageerror", (e) => problems.push(`${page.url()}: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && !/status of (400|401|403|409|415|422)|ERR_INTERNET_DISCONNECTED/.test(m.text()) && problems.push(`${page.url()}: ${m.text()}`));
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

test("a visitor creates an account, starts empty, and changes the password", async ({ page, request }) => {
  test.skip((await (await request.get("/api/auth/options")).json()).neon, "accounts live in Neon Auth here, see the next test");
  const email = `e2e-${Date.now()}@example.com`;
  await page.goto("/login");
  await page.getByRole("link", { name: "Create an account" }).click();
  await page.getByLabel("Name").fill("Asha Verma");
  await page.getByLabel("Email").fill(STUDENT.email);
  await page.getByRole("textbox", { name: /^Password/ }).fill("Quiet-river-7");
  await page.getByRole("button", { name: "Create my account" }).click();
  await expect(page.getByText("This address already has an account")).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await shot(page, "signup");
  await noSidewaysScroll(page);
  await page.getByRole("button", { name: "Create my account" }).click();
  await page.waitForURL(/\/dashboard$/);
  await page.goto("/tests");
  await expect(page.getByText("No tests yet")).toBeVisible(); // nothing of the other accounts
  await page.goto("/settings");
  await expect(page.getByText(email).first()).toBeVisible();
  await page.getByLabel("Current password").fill("Quiet-river-7");
  await page.getByRole("textbox", { name: /^New password/ }).fill("New-morning-8");
  await shot(page, "settings");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("Password saved")).toBeVisible();
  await page.context().clearCookies();
  await signIn(page, { email, password: "New-morning-8" }, /dashboard/);
});

// Needs e2e/neon-stand-in.mjs in place of Neon Auth, because the real one mails its codes.
test("Neon Auth: a mailed code opens the account, a forgotten password is replaced, Google works", async ({ page, request }) => {
  test.skip(!process.env.E2E_NEON_STAND_IN || !(await (await request.get("/api/auth/options")).json()).neon, "no stand-in for Neon Auth");
  const email = `e2e-${Date.now()}@example.com`;
  const code = page.getByRole("textbox", { name: /^Code/ }), newOne = page.getByRole("textbox", { name: /^New password/ });
  const signUp = async (password: string) => {
    await page.goto("/signup?next=%2Ftests");
    await page.getByLabel("Name").fill("Asha Verma");
    await page.getByLabel("Email").fill(email);
    await page.getByRole("textbox", { name: /^Password/ }).fill(password);
    await page.getByRole("button", { name: "Create my account" }).click();
  };
  await signUp("Strangers-pass-1"); // someone uses the address first and cannot read its mail
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await noSidewaysScroll(page);
  await shot(page, "code");
  await code.fill("111111");
  await page.getByRole("button", { name: "Confirm my email" }).click();
  await expect(page.getByText("That code isn't right")).toBeVisible();

  await signUp("Quiet-river-7"); // then the owner arrives
  await expect(page.getByRole("heading", { name: "This address is already in use" })).toBeVisible();
  await shot(page, "code-in-use");
  await code.fill("246810");
  await newOne.fill("Quiet-river-7");
  await page.getByRole("button", { name: "Save the password" }).click();
  await page.waitForURL(/\/tests$/);
  await expect(page.getByText("No tests yet")).toBeVisible();
  expect((await page.context().cookies()).map((c) => c.name).filter((n) => n.includes("session_token"))).toEqual([]); // only our own session stays

  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("Strangers-pass-1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("The email or password is not correct")).toBeVisible();
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send me a code" }).click();
  await code.fill("246810");
  await newOne.fill("New-morning-8");
  await page.getByRole("button", { name: "Save the password" }).click();
  await page.waitForURL(/\/dashboard$/);
  await page.goto("/settings");
  await page.getByRole("button", { name: "Email me a code" }).click();
  await expect(code).toBeVisible();
  await shot(page, "settings-code");
  await noSidewaysScroll(page);

  await page.context().clearCookies();
  await signIn(page, { email, password: "New-morning-8" }, /dashboard/);
  await page.context().clearCookies();
  await page.goto("/login?next=%2Fprogress");
  await shot(page, "login-neon");
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await page.waitForURL(/\/progress$/);
  await page.goto("/settings");
  await expect(page.getByText(/google-\d+@example.com/).first()).toBeVisible();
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
  await option("A").click();
  await option("B").click();
  await page.getByRole("button", { name: "Report a mistake" }).click();
  await page.getByRole("radio", { name: "Something else" }).check();
  await page.getByLabel("What did you find?").fill("Browser test 2"); // the digit must not choose an option
  await shot(page, "exam-report");
  await page.getByRole("button", { name: "Send report" }).click();
  await expect(page.getByRole("button", { name: "Reported" })).toBeVisible();
  await expect(option("B")).toBeChecked();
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
  await page.getByRole("button", { name: "Open full screen" }).click(); // a reload leaves full screen, without a warning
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
  await expect(page.getByRole("heading", { name: "Where your time went" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "What to study next" })).toBeVisible();
  await page.getByText("Good", { exact: true }).click();
  await page.getByText("Too hard", { exact: true }).click();
  await page.getByLabel("What should we improve? (optional)").fill("Browser test 3");
  await shot(page, "result-feedback");
  await page.getByRole("button", { name: "Send feedback" }).click();
  await expect(page.getByText("You rated this test Good, too hard")).toBeVisible();
  await shot(page, "result");
  await page.getByRole("radio", { name: /^Questions/ }).click();
  await expect(page.getByRole("article").first()).toBeVisible();
  await shot(page, "result-questions");
  await page.getByRole("radio", { name: /^All \d/ }).click();
  await expect(page.getByRole("article", { name: "Question 1", exact: true }).getByText("Being checked")).toBeVisible();
});

test("leaving full screen warns, and the third time submits the test", async ({ page }) => {
  await signIn(page, STUDENT, /dashboard/);
  await page.goto("/tests/new?kind=chapter");
  await page.getByRole("checkbox").first().check();
  await page.getByLabel("Number of questions").fill("5");
  await page.getByRole("button", { name: "Create test" }).click();
  await page.waitForURL(/\/tests\/[0-9a-f-]{36}/);
  await page.getByRole("button", { name: "Start the test" }).click();
  await page.waitForURL(/\/exam\//);
  await expect(page.getByRole("timer")).toBeVisible();
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(true);
  await page.getByRole("radio").nth(1).click();
  await page.keyboard.press("Control+c");
  await expect(page.getByText("Copying is off during the test.")).toBeVisible();
  for (const n of [1, 2]) {
    await page.evaluate(() => document.exitFullscreen());
    const cover = page.getByRole("dialog", { name: `Warning ${n} of 3` });
    await expect(cover).toBeVisible();
    await shot(page, `exam-warning-${n}`);
    await cover.getByRole("button", { name: "Back to the test" }).click();
    await expect(cover).toBeHidden();
    await expect(page.getByRole("radio").nth(1)).toBeChecked();
  }
  await page.evaluate(() => document.exitFullscreen());
  await page.waitForURL(/\/results\//);
  await expect(page.getByText("Submitted automatically after 3 warnings", { exact: false })).toBeVisible();
});

test("mistake notebook: try a question again and see when it comes back", async ({ page }) => {
  await signIn(page, STUDENT, /dashboard/);
  await page.goto("/notebook");
  await expect(page.getByText("Still learning")).toBeVisible();
  await shot(page, "notebook");
  const start = page.getByRole("button", { name: /^Start/ });
  if (!(await start.isVisible())) return; // every mistake was made today
  await start.click();
  await expect(page.getByRole("heading", { name: /^Question 1/ })).toBeVisible();
  await shot(page, "notebook-question");
  await page.getByRole("radiogroup", { name: "Options" }).getByRole("radio").first().click();
  await page.getByRole("button", { name: "Check answer" }).click();
  await expect(page.locator("main").getByRole("status")).toContainText("comes back");
  await expect(page.getByRole("article")).toBeVisible();
  await shot(page, "notebook-answer");
  await page.getByRole("button", { name: "Stop here" }).click();
  await expect(page.getByRole("heading", { name: "Mistake notebook" })).toBeVisible();
});

test("administrator: closes the report from the exam with a reply", async ({ page }) => {
  await signIn(page, ADMIN, /admin/);
  await page.goto("/admin/reports");
  const item = page.getByRole("listitem").filter({ hasText: "Browser test 2" }).first();
  await expect(item).toBeVisible();
  await shot(page, "admin-reports");
  await item.getByRole("button", { name: /^Correct/ }).click();
  await expect(page.getByLabel("Where to read about it")).toBeVisible();
  await shot(page, "admin-reports-editor");
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await item.getByRole("button", { name: /^Close the reports/ }).click();
  await page.getByLabel("Reply to the students (optional)").fill("Checked, nothing is wrong");
  await page.getByRole("button", { name: "Close reports" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("radio", { name: "No mistake found" }).click();
  await expect(page.getByText("Your reply: Checked, nothing is wrong").first()).toBeVisible();
});

test("administrator: reads what the student thought of the test", async ({ page }) => {
  await signIn(page, ADMIN, /admin/);
  await page.getByRole("link", { name: "Student feedback" }).first().click();
  await page.getByRole("radio", { name: "With a comment" }).click();
  await expect(page.getByText("Browser test 3").first()).toBeVisible();
  await shot(page, "admin-feedback");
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

test("question bank: chapters with their book and unit, then a test from one", async ({ page }) => {
  await signIn(page, STUDENT, /dashboard/);
  await page.getByRole("link", { name: "Question bank" }).first().click();
  await page.waitForURL(/\/bank$/);
  await expect(page.getByText(/^Syllabus unit \d+/).or(page.getByText(/Syllabus unit \d+/)).first()).toBeVisible();
  await expect(page.getByText(/NCERT/).first()).toBeVisible();
  await shot(page, "bank");
  await page.getByRole("button", { name: /^Practise/ }).and(page.locator(":enabled")).first().click();
  await page.waitForURL(/\/tests\/[0-9a-f-]{36}/);
  await expect(page.getByText(/Every question is from the question bank/)).toBeVisible();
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
  for (const p of ["/dashboard", "/tests", "/tests/new", "/notebook", "/papers", "/bank", "/progress", "/pattern", "/syllabus", "/settings", "/assistant"]) {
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
  for (const p of ["/", "/dashboard", "/progress", "/notebook", "/papers"]) {
    await page.goto(p);
    await shot(page, `d${p.replaceAll("/", "-")}`);
  }
});
