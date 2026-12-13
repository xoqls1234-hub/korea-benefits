// ─────────────────────────────────────────────────────────────
// 실시간 방문자 카운터 (Cloudflare Pages Function + D1)
//   GET  /api/visit  → 오늘·누적 방문자 수만 조회 (D1 쓰기 없음)
//   POST /api/visit  → 오늘·누적 +1 후 조회 (같은 날 첫 방문 1회만)
//
// · D1 바인딩 이름: env.DB
// · 테이블은 최초 요청 시 자동 생성 (별도 SQL 수동 실행 불필요)
// · DB 미연결·한도 초과·오류 시에도 페이지가 깨지지 않도록
//   항상 200 + { ok:false, fallback:true } 로 조용히 폴백한다.
// ─────────────────────────────────────────────────────────────

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const DISPLAY_CAP = 100000; // '10만+' 상한 (이후 표기는 클라이언트에서 10만+)

const SCHEMA_SQL = [
  'CREATE TABLE IF NOT EXISTS daily_visits (day TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0)',
  'CREATE TABLE IF NOT EXISTS total_visits (id INTEGER PRIMARY KEY CHECK (id = 1), count INTEGER NOT NULL DEFAULT 0)'
];

// 웜 아이솔레이트에서는 스키마 생성을 한 번만 실행한다.
let schemaReady = false;

function kstDay(date) {
  const d = date ? new Date(date.getTime() + KST_OFFSET_MS) : new Date(Date.now() + KST_OFFSET_MS);
  return d.toISOString().slice(0, 10);
}

function jsonResponse(body, status) {
  return new Response(JSON.stringify(body), {
    status: status || 200,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': 'no-store, no-cache, must-revalidate',
      'access-control-allow-origin': '*'
    }
  });
}

function toCount(value) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

async function ensureSchema(db) {
  if (schemaReady) return;
  await db.batch(SCHEMA_SQL.map((sql) => db.prepare(sql)));
  schemaReady = true;
}

async function readCounts(db, day) {
  const result = await db.batch([
    db.prepare('SELECT count FROM daily_visits WHERE day = ?').bind(day),
    db.prepare('SELECT count FROM total_visits WHERE id = 1')
  ]);
  const dayRow = (result[0] && result[0].results && result[0].results[0]) || null;
  const totalRow = (result[1] && result[1].results && result[1].results[0]) || null;
  return {
    today: toCount(dayRow && dayRow.count),
    total: toCount(totalRow && totalRow.count)
  };
}

export async function onRequest(context) {
  const request = context.request;
  const env = context.env || {};
  const method = String(request.method || 'GET').toUpperCase();

  if (method === 'OPTIONS') {
    return new Response(null, {
      status: 204,
      headers: {
        'access-control-allow-origin': '*',
        'access-control-allow-methods': 'GET, POST, OPTIONS',
        'access-control-allow-headers': 'content-type'
      }
    });
  }

  if (method !== 'GET' && method !== 'POST') {
    return jsonResponse({ ok: false, fallback: true });
  }

  const db = env.DB;
  if (!db) {
    // D1 바인딩(DB)이 아직 연결되지 않은 상태 — 화면은 '-' 로 조용히 유지된다.
    return jsonResponse({ ok: false, fallback: true });
  }

  const day = kstDay();

  try {
    await ensureSchema(db);

    if (method === 'POST') {
      await db.batch([
        db.prepare(
          'INSERT INTO daily_visits (day, count) VALUES (?, 1) ' +
            'ON CONFLICT(day) DO UPDATE SET count = count + 1'
        ).bind(day),
        db.prepare(
          'INSERT INTO total_visits (id, count) VALUES (1, 1) ' +
            'ON CONFLICT(id) DO UPDATE SET count = count + 1'
        )
      ]);
    }

    let counts;
    try {
      counts = await readCounts(db, day);
    } catch (readErr) {
      // 스키마 캐시가 어긋난 경우(DB 재생성 등) 한 번만 다시 만들고 재시도
      schemaReady = false;
      await ensureSchema(db);
      counts = await readCounts(db, day);
    }

    const body = { ok: true, today: counts.today, total: counts.total };
    if (counts.today >= DISPLAY_CAP || counts.total >= DISPLAY_CAP) {
      body.capped = true;
    }
    return jsonResponse(body);
  } catch (err) {
    // D1 한도 초과·바인딩 오류·SQL 오류 등 → 조용히 폴백
    schemaReady = false;
    return jsonResponse({ ok: false, fallback: true });
  }
}
