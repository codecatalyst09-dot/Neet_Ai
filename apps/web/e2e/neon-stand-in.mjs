// A small stand-in for Neon Auth, for the browser tests: node e2e/neon-stand-in.mjs [port]
// It answers the few requests this site makes, as the real one did on 2026-12-31, and sends no mail. The code is always 246810.
import { generateKeyPairSync, randomUUID, sign } from "node:crypto";
import { createServer } from "node:http";

const port = Number(process.argv[2] ?? 8099), at = `http://127.0.0.1:${port}`, base = "/neondb/auth", CODE = "246810";
const { privateKey, publicKey } = generateKeyPairSync("ed25519");
const people = new Map(), sessions = new Map(), googles = new Map();
const b64 = (v) => Buffer.from(typeof v === "string" ? v : JSON.stringify(v)).toString("base64url");
const note = (u) => {
  const now = Math.floor(Date.now() / 1000), text = `${b64({ alg: "EdDSA", kid: "k1" })}.${b64({ sub: u.id, email: u.email, emailVerified: u.emailVerified, name: u.name, iat: now, exp: now + 900, iss: at, aud: at })}`;
  return `${text}.${sign(null, Buffer.from(text), privateKey).toString("base64url")}`;
};
const COOKIE = "__Secure-neon-auth.session_token";
const cookie = (v, age = 600) => `${COOKIE}=${v}; Max-Age=${age}; Path=/; HttpOnly; Secure; SameSite=None; Partitioned`;
const person = (u) => ({ image: null, createdAt: new Date(0).toISOString(), updatedAt: new Date(0).toISOString(), role: "authenticated", banned: false, ...u, password: undefined });
const open = (u) => { const id = randomUUID(); sessions.set(id, u); return [200, { token: id, status: true, redirect: false, user: person(u) }, [cookie(id)]]; };
const no = (status, code) => [status, { code, message: code }];
const add = (u) => { people.set(u.email, u); return u; };

const routes = {
  "POST /sign-up/email": ({ name, email, password }) => {
    const taken = people.has(email), u = taken ? { name, email, emailVerified: false, id: randomUUID(), role: null } : add({ id: randomUUID(), name, email, password, emailVerified: false });
    return [200, { token: null, user: person(u) }];
  },
  "POST /sign-in/email": ({ email, password }) => {
    const u = people.get(email);
    if (!u || u.password !== password) return no(401, "INVALID_EMAIL_OR_PASSWORD");
    return u.emailVerified ? open(u) : no(403, "EMAIL_NOT_VERIFIED");
  },
  "POST /email-otp/send-verification-otp": () => [200, { success: true }],
  "POST /email-otp/request-password-reset": () => [200, { success: true }],
  "POST /email-otp/verify-email": ({ email, otp }) => {
    const u = people.get(email);
    if (!u || otp !== CODE) return no(400, "INVALID_OTP");
    u.emailVerified = true;
    return open(u);
  },
  "POST /email-otp/reset-password": ({ email, otp, password }) => {
    const u = people.get(email);
    if (!u || otp !== CODE) return no(400, "INVALID_OTP");
    Object.assign(u, { password, emailVerified: true });
    return [200, { success: true }];
  },
  // Google itself is skipped: the browser comes straight back with the one-time value that opens the session
  "POST /sign-in/social": ({ callbackURL }) => {
    const once = randomUUID(), challenge = randomUUID(), back = new URL(callbackURL);
    back.searchParams.set("neon_auth_session_verifier", once);
    googles.set(once, challenge);
    return [200, { url: back.href, redirect: true }, [`__Secure-neon-auth.session_challenge=${challenge}; Max-Age=600; Path=/; HttpOnly; Secure; SameSite=None; Partitioned`]];
  },
  "GET /get-session": (_, { query, cookies, mine }) => {
    const once = query.get("neon_auth_session_verifier");
    if (once) {
      if (!googles.has(once) || !cookies.includes(googles.get(once))) return no(400, "VERIFICATION_NOT_FOUND");
      googles.delete(once);
      const u = add({ id: randomUUID(), name: "Ravi Google", email: `google-${Date.now()}@example.com`, emailVerified: true }), [status, body, set] = open(u);
      return [status, { session: { id: body.token, token: body.token, userId: u.id, expiresAt: new Date(Date.now() + 6e5).toISOString(), createdAt: new Date().toISOString(), updatedAt: new Date().toISOString() }, user: person(u) }, set];
    }
    return [200, mine ? { session: { id: "s", token: "s", userId: mine.id, expiresAt: new Date(Date.now() + 6e5).toISOString() }, user: person(mine) } : null];
  },
  "GET /token": (_, { mine }) => (mine ? [200, { token: note(mine) }] : no(401, "UNAUTHORIZED")),
  "POST /sign-out": () => [200, { success: true }, [cookie("", 0)]],
  "GET /.well-known/jwks.json": () => [200, { keys: [{ ...publicKey.export({ format: "jwk" }), alg: "EdDSA", kid: "k1" }] }],
};

createServer(async (req, res) => {
  let text = "";
  for await (const part of req) text += part;
  const url = new URL(req.url, at), cookies = req.headers.cookie ?? "", route = routes[`${req.method} ${url.pathname.replace(base, "")}`];
  const mine = sessions.get(cookies.match(/__Secure-neon-auth\.session_token=([^;]+)/)?.[1]);
  const [status, body, set = []] = route ? route(text ? JSON.parse(text) : {}, { query: url.searchParams, cookies, mine }) : no(404, "NOT_FOUND");
  res.writeHead(status, { "content-type": "application/json", ...(set.length ? { "set-cookie": set } : {}) }).end(JSON.stringify(body));
}).listen(port, "127.0.0.1", () => console.log(`Neon stand-in on ${at}${base}`));
