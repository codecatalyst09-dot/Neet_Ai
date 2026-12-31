import type { User } from "@neet/shared-types";
import { api } from "@/lib/api";

/** Signing in through Neon Auth: mailed codes, passwords and Google. Each way ends by swapping Neon's signed note for our own session. */
export class IdentityError extends Error {
  constructor(message: string, readonly code: string) {
    super(message);
  }
}
/** What the person has to do next, when they aren't signed in yet. */
export type Next = "code" | "new-password";

const MESSAGES: Record<string, string> = {
  INVALID_EMAIL_OR_PASSWORD: "The email or password is not correct",
  EMAIL_NOT_VERIFIED: "Confirm your email address first.",
  INVALID_OTP: "That code isn't right. Use the one in the newest email.",
  OTP_EXPIRED: "This code has run out. Send a new one.",
  TOO_MANY_ATTEMPTS: "Too many wrong codes. Send a new one.",
  INVALID_EMAIL: "Enter your email address",
  PASSWORD_TOO_SHORT: "Use at least 8 characters",
  PASSWORD_TOO_LONG: "Use a shorter password",
};
// Neon's package throws, renames the code and changes some statuses. What the service itself said is under `error`.
type Problem = { code?: string; status?: number; error?: { code?: string; status?: number } };

function explain(e: unknown): IdentityError {
  const outer = (e ?? {}) as Problem, code = outer.error?.code ?? outer.code ?? "", status = outer.error?.status ?? outer.status;
  if (MESSAGES[code]) return new IdentityError(MESSAGES[code], code);
  if (status === 429) return new IdentityError("Too many tries. Wait a minute, then try again.", "SLOW_DOWN");
  return new IdentityError("The sign-in service isn't answering. Try again in a moment.", code || "UNREACHABLE");
}

const load = () => import("@neon/auth").then((m) => m.createAuthClient(`${window.location.origin}/identity`));
let client: ReturnType<typeof load> | undefined;

/** Neon's answer, or an IdentityError with a sentence for the page. */
async function ask<T>(call: (neon: Awaited<ReturnType<typeof load>>) => Promise<{ data: T; error: unknown }>): Promise<NonNullable<T>> {
  let r: { data: T; error: unknown };
  try {
    client ??= load();
    r = await call(await client);
  } catch (e) {
    client = undefined; // loading it may have failed
    throw explain(e);
  }
  if (r.error || r.data == null) throw explain(r.error);
  return r.data;
}

/** Opens our session, then drops Neon's, so that one sign-out is enough on a shared computer. */
async function enter({ newPassword = false, method = "email" }: { newPassword?: boolean; method?: "email" | "google" } = {}): Promise<User> {
  try {
    const { token } = await ask((n) => n.token());
    return await api<User>("/auth/neon", { json: { token, new_password: newPassword, method } });
  } finally {
    await ask((n) => n.signOut()).catch(() => {});
  }
}

export const sendCode = (email: string) => ask((n) => n.emailOtp.sendVerificationOtp({ email, type: "email-verification" }));
export const sendPasswordCode = (email: string) => ask((n) => n.emailOtp.requestPasswordReset({ email }));

/** Tries the password. A right one for an address nobody has confirmed answers "code". */
async function tryPassword(email: string, password: string): Promise<User | "code"> {
  try {
    await ask((n) => n.signIn.email({ email, password }));
  } catch (e) {
    if (e instanceof IdentityError && e.code === "EMAIL_NOT_VERIFIED") return "code";
    throw e;
  }
  return enter();
}

export async function signIn(email: string, password: string): Promise<User | Next> {
  const r = await tryPassword(email, password);
  if (r === "code") await sendCode(email);
  return r;
}

/**
 * Neon answers alike whether or not the address is taken, and keeps the password of whoever used it first. So the password is tried
 * before a code is asked for: if it is refused, someone else may have chosen the one on file, and confirming the address would let
 * them in. A new password, set with a mailed code, shuts them out.
 */
export async function signUp(name: string, email: string, password: string): Promise<User | Next> {
  const { user } = await ask((n) => n.signUp.email({ name, email, password }));
  try {
    const r = await tryPassword(email, password);
    // Only the first sign-up mails a code by itself. For an address on file, Neon's answer leaves the role empty.
    if (r === "code" && (user as { role?: string | null }).role == null) await sendCode(email);
    return r;
  } catch (e) {
    if (!(e instanceof IdentityError) || e.code !== "INVALID_EMAIL_OR_PASSWORD") throw e;
    await sendPasswordCode(email);
    return "new-password";
  }
}

export async function confirm(email: string, code: string): Promise<User> {
  await ask((n) => n.emailOtp.verifyEmail({ email, otp: code }));
  return enter();
}

/** The mailed code also proves the address, so this works for an account that was never confirmed. */
export async function setPassword(email: string, code: string, password: string): Promise<User> {
  await ask((n) => n.emailOtp.resetPassword({ email, otp: code, password }));
  await ask((n) => n.signIn.email({ email, password }));
  return enter({ newPassword: true });
}

const VERIFIER = "neon_auth_session_verifier";

/** Leaves for Google, which comes back to the sign-in page. */
export async function google(next: string | null) {
  const back = (state: string) => `${window.location.origin}/login?${new URLSearchParams({ google: state, ...(next ? { next } : {}) })}`;
  await ask((n) => n.signIn.social({ provider: "google", callbackURL: back("back"), errorCallbackURL: back("failed") }));
}

let returning: Promise<User> | undefined;
export const backFromGoogle = (params: URLSearchParams) => params.has(VERIFIER);
/** Google's answer works once, so a page that draws twice shares one attempt. */
export function finishGoogle(): Promise<User> {
  returning ??= ask((n) => n.getSession()).then(() => enter({ method: "google" })).finally(() => { returning = undefined; });
  return returning;
}
