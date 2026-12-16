// Tales Alive alarm clock on Cloudflare (free, reliable): starts the GitHub cloud runs on time.
const REPO = "osabryy10/tales-alive";
async function start(env, workflow) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json",
               "User-Agent": "tales-alive-timer", "X-GitHub-Api-Version": "2022-11-28" },
    body: JSON.stringify({ ref: "main" }),
  });
  return r.status;
}
export default {
  async scheduled(event, env, ctx) {
    // 17:30 UTC = 7:30 PM Cairo -> the evening shift (makes the film once its week is over); every 30 minutes -> phone app update and notifications
    ctx.waitUntil(start(env, event.cron === "30 17 * * *" ? "daily.yml" : "tick.yml"));
  },
  async fetch() { return new Response("Tales Alive timer is running."); },
};
