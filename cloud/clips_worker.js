// Tales Alive clip box on Cloudflare (free): the phone drops Veo clips here, the cloud film editor picks them up.
const ORIGIN = "https://osabryy10.github.io";
const cors = { "Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Headers": "Authorization,Content-Type",
               "Access-Control-Allow-Methods": "GET,PUT,DELETE,OPTIONS", "Cache-Control": "no-store" };
const say = (b, s = 200, h = {}) => new Response(b, { status: s, headers: { ...cors, ...h } });
const enc = new TextEncoder();
async function same(a, b) {
  const [x, y] = await Promise.all([a, b].map(v => crypto.subtle.digest("SHA-256", enc.encode(v))));
  return crypto.subtle.timingSafeEqual(x, y);
}
export default {
  async fetch(req, env) {
    if (req.method === "OPTIONS") return say(null, 204);
    if (!(await same(req.headers.get("Authorization") || "", "Bearer " + env.FILM_KEY))) return say("wrong code", 401);
    const m = new URL(req.url).pathname.match(/^\/([\w-]{1,60})(?:\/(\d{1,3}))?$/);
    if (!m) return say("not found", 404);
    const [, film, n] = m;
    if (n === undefined) {   // which scenes have arrived
      if (req.method !== "GET") return say("no", 405);
      const l = await env.CLIPS.list({ prefix: film + "/" });
      return say(JSON.stringify(l.keys.map(k => ({ n: +k.name.split("/")[1], skip: !!k.metadata?.skip }))), 200,
                 { "Content-Type": "application/json" });
    }
    const key = `${film}/${n}`;
    if (req.method === "PUT") {
      const b = await req.arrayBuffer();
      const skip = b.byteLength === 0;   // an empty upload = "Google blocked this scene, use a real photo"
      if (b.byteLength > 25e6) return say("too big", 413);
      const head = new Uint8Array(b.slice(0, 2)), jpeg = +n >= 800 && head[0] === 0xff && head[1] === 0xd8;   // 800+ = real photos
      if (!skip && !jpeg && new TextDecoder("latin1").decode(b.slice(4, 8)) !== "ftyp") return say("not a video", 415);
      await env.CLIPS.put(key, b, { metadata: { skip }, expirationTtl: 60 * 86400 });
      return say("ok");
    }
    if (req.method === "DELETE") { await env.CLIPS.delete(key); return say("ok"); }
    const v = await env.CLIPS.get(key, "arrayBuffer");
    return v === null ? say("missing", 404) : say(v, 200, { "Content-Type": "video/mp4" });
  },
};
