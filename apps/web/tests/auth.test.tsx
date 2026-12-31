import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRouter } from "next/navigation";
import { useSWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SettingsPage from "@/app/(app)/settings/page";
import { LoginForm } from "@/app/login/form";
import { ResetForm } from "@/app/reset/form";
import { SignupForm } from "@/app/signup/form";
import { RequireSession } from "@/components/session";
import { useApi } from "@/lib/api";
import { serve, show, Status } from "./helpers";

/** Neon's own package, answering as the real service did when it was tried on 2026-12-31. */
const neon = vi.hoisted(() => ({
  signUp: { email: vi.fn() }, signIn: { email: vi.fn(), social: vi.fn() }, signOut: vi.fn(), token: vi.fn(), getSession: vi.fn(),
  emailOtp: { sendVerificationOtp: vi.fn(), verifyEmail: vi.fn(), requestPasswordReset: vi.fn(), resetPassword: vi.fn() },
}));
vi.mock("@neon/auth", () => ({ createAuthClient: () => neon }));
const ok = (data: unknown = {}) => ({ data, error: null }), bad = (code: string, status = 400) => Object.assign(new Error("from the package"), { code: "renamed_by_the_package", status: 422, error: { code: code || undefined, status } });
beforeEach(() => {
  for (const f of [neon.signUp.email, neon.signIn.email, neon.signIn.social, neon.signOut, neon.token, neon.getSession, ...Object.values(neon.emailOtp)]) f.mockReset().mockResolvedValue(ok());
  neon.token.mockResolvedValue(ok({ token: "signed-note" }));
  neon.signUp.email.mockResolvedValue(ok({ user: { role: "authenticated" } }));
});

const asha = { id: "u1", role: "student", email: "asha@example.com", full_name: "Asha", target_year: null, target_score: null, has_password: true, verified: false };
const options = (neon: boolean) => ({ "GET /auth/options": { neon } });
afterEach(() => window.history.replaceState(null, "", "/"));

async function fillIn(password = "Quiet-river-7") {
  await userEvent.type(screen.getByLabelText("Name"), "Asha");
  await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
  await userEvent.type(screen.getByLabelText(/^Password/), password);
  await userEvent.click(screen.getByRole("button", { name: "Create my account" }));
}

describe("creating an account", () => {
  it("explains a refusal, then opens the page the visitor wanted", async () => {
    window.history.replaceState(null, "", "/signup?next=%2Fnotebook");
    let good = false;
    const calls = serve({ ...options(false), "POST /auth/signup": () => (good ? asha : new Status(409, "This address already has an account. Sign in instead.")) });
    show(<SignupForm />);
    await fillIn();
    expect(await screen.findByRole("alert")).toHaveTextContent("already has an account");
    expect(screen.queryByRole("button", { name: /Google/ })).toBeNull();
    good = true;
    await userEvent.click(screen.getByRole("button", { name: "Create my account" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/notebook"));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ full_name: "Asha", email: "asha@example.com", password: "Quiet-river-7" });
  });

  it("refuses a short password before anything is sent", async () => {
    const calls = serve(options(true));
    show(<SignupForm />);
    await fillIn("short");
    expect(await screen.findByText("Use at least 8 characters")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    expect(neon.signUp.email).not.toHaveBeenCalled();
  });

  it("asks for the mailed code, then swaps Neon's note for our own session", async () => {
    const calls = serve({ ...options(true), "POST /auth/neon": asha });
    neon.signIn.email.mockRejectedValue(bad("EMAIL_NOT_VERIFIED", 403));
    show(<SignupForm />);
    await fillIn();
    expect(await screen.findByRole("heading", { name: "Check your email" })).toBeInTheDocument();
    expect(screen.getByText(/asha@example.com/)).toBeInTheDocument();
    expect(neon.emailOtp.sendVerificationOtp).not.toHaveBeenCalled(); // signing up has mailed one already
    neon.emailOtp.verifyEmail.mockRejectedValueOnce(bad("INVALID_OTP"));
    await userEvent.type(screen.getByLabelText(/^Code/), "111111");
    await userEvent.click(screen.getByRole("button", { name: "Confirm my email" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("code isn't right");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.clear(screen.getByLabelText(/^Code/));
    await userEvent.type(screen.getByLabelText(/^Code/), "246810");
    await userEvent.click(screen.getByRole("button", { name: "Confirm my email" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/dashboard"));
    expect(calls.filter((c) => c.method === "POST")).toEqual([{ method: "POST", path: "/auth/neon", body: { token: "signed-note", new_password: false, method: "email" } }]);
    expect(neon.signOut).toHaveBeenCalled(); // one sign-out has to be enough on a shared computer
  });

  it("mails another code to someone who signed up before and never confirmed", async () => {
    serve(options(true));
    neon.signUp.email.mockResolvedValue(ok({ user: { role: null } }));
    neon.signIn.email.mockRejectedValue(bad("EMAIL_NOT_VERIFIED", 403));
    show(<SignupForm />);
    await fillIn();
    await screen.findByRole("heading", { name: "Check your email" });
    expect(neon.emailOtp.sendVerificationOtp).toHaveBeenCalledWith({ email: "asha@example.com", type: "email-verification" });
  });

  it("never confirms an address under a password somebody else chose", async () => {
    const calls = serve({ ...options(true), "POST /auth/neon": asha });
    neon.signUp.email.mockResolvedValue(ok({ user: { role: null } }));
    neon.signIn.email.mockRejectedValueOnce(bad("INVALID_EMAIL_OR_PASSWORD", 401));
    show(<SignupForm />);
    await fillIn();
    expect(await screen.findByRole("heading", { name: "This address is already in use" })).toBeInTheDocument();
    expect(neon.emailOtp.requestPasswordReset).toHaveBeenCalledWith({ email: "asha@example.com" });
    expect(neon.emailOtp.sendVerificationOtp).not.toHaveBeenCalled();
    await userEvent.type(screen.getByLabelText(/^Code/), "246810");
    await userEvent.type(screen.getByLabelText(/^New password/), "Quiet-river-7");
    await userEvent.click(screen.getByRole("button", { name: "Save the password" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/dashboard"));
    expect(neon.emailOtp.resetPassword).toHaveBeenCalledWith({ email: "asha@example.com", otp: "246810", password: "Quiet-river-7" });
    expect(neon.emailOtp.verifyEmail).not.toHaveBeenCalled();
    expect(calls.at(-1)!.body).toEqual({ token: "signed-note", new_password: true, method: "email" });
  });
});

describe("a forgotten password", () => {
  it("is replaced with a mailed code", async () => {
    serve({ ...options(true), "POST /auth/neon": asha });
    show(<ResetForm />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    await userEvent.type(await screen.findByLabelText(/^Code/), "246810");
    await userEvent.type(screen.getByLabelText(/^New password/), "Password123");
    await userEvent.click(screen.getByRole("button", { name: "Save the password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("too easy");
    await userEvent.clear(screen.getByLabelText(/^New password/));
    await userEvent.type(screen.getByLabelText(/^New password/), "New-morning-8");
    await userEvent.click(screen.getByRole("button", { name: "Save the password" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/dashboard"));
  });
});

describe("the sign-in page", () => {
  it("carries the wanted page to Google and explains what went wrong there", async () => {
    window.history.replaceState(null, "", "/login?next=%2Fprogress&google=failed&error=account_not_linked");
    serve(options(true));
    show(<LoginForm />);
    expect(screen.getByRole("alert")).toHaveTextContent("Forgot your password");
    await userEvent.click(await screen.findByRole("button", { name: "Continue with Google" }));
    await waitFor(() => expect(neon.signIn.social).toHaveBeenCalled());
    const asked = neon.signIn.social.mock.calls[0][0];
    expect(asked.provider).toBe("google");
    expect(new URL(asked.callbackURL).pathname + new URL(asked.callbackURL).search).toBe("/login?google=back&next=%2Fprogress");
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute("href", "/signup?next=%2Fprogress");
    expect(screen.getByRole("link", { name: "Forgot your password?" })).toHaveAttribute("href", "/reset?next=%2Fprogress");
  });

  it("finishes the way back from Google by itself", async () => {
    window.history.replaceState(null, "", "/login?google=back&next=%2Fprogress&neon_auth_session_verifier=once");
    const calls = serve({ ...options(true), "POST /auth/neon": asha });
    show(<LoginForm />);
    expect(screen.getByRole("heading", { name: "Signing you in" })).toBeInTheDocument();
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/progress"));
    expect(neon.getSession).toHaveBeenCalledTimes(1);
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ token: "signed-note", new_password: false, method: "google" });
  });

  it("asks our own server first, so the administrator's password never reaches Neon", async () => {
    serve({ ...options(true), "POST /auth/login": { ...asha, role: "admin" } });
    show(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "admin@neet.ai");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/admin"));
    expect(neon.signIn.email).not.toHaveBeenCalled();
  });

  it("asks Neon next, and mails a code to an address that was never confirmed", async () => {
    serve({ ...options(true), "POST /auth/login": new Status(401, "The email or password is not correct") });
    neon.signIn.email.mockRejectedValueOnce(bad("INVALID_EMAIL_OR_PASSWORD", 401)).mockRejectedValueOnce(bad("", 429)).mockRejectedValue(bad("EMAIL_NOT_VERIFIED", 403));
    show(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    for (const says of ["not correct", "Too many tries"]) {
      await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
      await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(says));
    }
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Confirm your email" })).toBeInTheDocument();
    expect(neon.emailOtp.sendVerificationOtp).toHaveBeenCalledTimes(1);
  });

  it("forgets the last account's data, even when its session simply ran out", async () => {
    serve({ ...options(false), "GET /mock-tests": () => new Promise(() => {}), "POST /auth/login": asha });
    function Before() { const { mutate } = useSWRConfig(); return <button onClick={() => void mutate("/mock-tests", "the last person's tests", { revalidate: false })}>fill</button>; }
    function After() { return <p>{useApi<string>("/mock-tests").data ?? "nothing"}</p>; }
    show(<><Before /><LoginForm /><After /></>);
    await userEvent.click(screen.getByRole("button", { name: "fill" }));
    expect(await screen.findByText("the last person's tests")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Email"), "asha@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.queryByText("the last person's tests")).toBeNull());
    expect(screen.getByText("nothing")).toBeInTheDocument();
  });
});

describe("the password in Settings", () => {
  it("asks for the current one and explains a wrong one", async () => {
    let good = false;
    const calls = serve({ "GET /auth/me": asha, "POST /auth/password": () => (good ? asha : new Status(400, "Your current password isn't right.")) });
    show(<RequireSession><SettingsPage /></RequireSession>);
    await userEvent.type(await screen.findByLabelText("Current password"), "old");
    await userEvent.type(screen.getByLabelText(/^New password/), "New-morning-8");
    await userEvent.click(screen.getByRole("checkbox", { name: "Show it" }));
    expect(screen.getByLabelText(/^New password/)).toHaveAttribute("type", "text");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("current password isn't right");
    good = true;
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    await waitFor(() => expect(screen.getByLabelText("Current password")).toHaveValue(""));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ current: "old", password: "New-morning-8" });
  });

  it("is changed with a mailed code for an account in Neon Auth", async () => {
    const calls = serve({ "GET /auth/me": { ...asha, has_password: false, verified: true }, "POST /auth/neon": asha });
    show(<RequireSession><SettingsPage /></RequireSession>);
    await userEvent.click(await screen.findByRole("button", { name: "Email me a code" }));
    expect(neon.emailOtp.requestPasswordReset).toHaveBeenCalledWith({ email: "asha@example.com" });
    expect(screen.queryByLabelText("Current password")).toBeNull();
    await userEvent.type(await screen.findByLabelText(/^Code/), "246810");
    await userEvent.type(screen.getByLabelText(/^New password/), "New-morning-8");
    await userEvent.click(screen.getByRole("button", { name: "Save the password" }));
    expect(await screen.findByRole("button", { name: "Email me a code" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ token: "signed-note", new_password: true, method: "email" });
  });
});
