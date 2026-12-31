import { createHash, randomBytes } from "node:crypto";
import { createNeonAuth } from "@neon/auth/next/server";

/**
 * Neon Auth, answered from this site's own address so its cookies stay first-party. It cannot live under /api, which goes to
 * the Python server. Nothing here decides what a visitor may see: lib/identity.ts swaps this sign-in for our own session.
 */
const baseUrl = process.env.NEON_AUTH_BASE_URL;
// Neon's helper signs a short-lived cookie. Its key is made from ours, so that neither can stand in for the other.
const secret = createHash("sha256").update(`neon-auth-cookie:${process.env.JWT_SECRET || randomBytes(32).toString("hex")}`).digest("hex");
const off = async () => Response.json({ message: "Neon Auth is not set up on this server" }, { status: 404 });

export const { GET, POST } = baseUrl ? createNeonAuth({ baseUrl, cookies: { secret } }).handler() : { GET: off, POST: off };
