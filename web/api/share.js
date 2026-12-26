// The only server code of the sharing page: asks the database for one link's items.
// Its login (LODA_READER_URL) can run get_share and nothing else. Whatever goes wrong, the answer is
// the same as for a link that doesn't exist, and nothing is logged.
import pg from "pg";

async function getShare(id) {
  const db = new pg.Client({
    connectionString: process.env.LODA_READER_URL,
    connectionTimeoutMillis: 8000,
    query_timeout: 8000,
  });
  db.on("error", () => {});
  try {
    await db.connect();
    return (await db.query("SELECT public.get_share($1) AS share", [id])).rows[0].share;
  } finally {
    db.end().catch(() => {});
  }
}

export default async function handler(req, res) {
  let share = null;
  try {
    const id = new URL(req.url, "http://localhost").searchParams.get("id") || "";
    if (req.method === "GET" && /^[\w-]{20,64}$/.test(id)) share = await getShare(id);
  } catch {
    share = null;
  }
  res.statusCode = 200;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(share ?? null));
}
