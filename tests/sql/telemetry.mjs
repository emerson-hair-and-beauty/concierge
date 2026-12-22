import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { PGlite } from '@electric-sql/pglite';

const db = new PGlite();
let checks = 0;
const check = (actual, expected) => { assert.deepEqual(actual, expected); checks++; };
const rejected = async (sql, params = []) => {
  await assert.rejects(db.query(sql, params));
  checks++;
};

try {
  await db.exec('CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS;');
  const migration = await readFile(new URL('../../scripts/sql/create_telemetry.sql', import.meta.url), 'utf8');
  await db.exec(migration);
  await db.exec(migration); // Idempotent re-run check

  const eid = randomUUID();
  await db.query(
    `INSERT INTO conversation_telemetry(
       id, execution_id, user_id, session_id, turn_index, primary_job,
       context_tags, emergent_themes, topic_summary, products_shown,
       unmet_need, gap_type, gap_detail
     ) VALUES ($1,$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
     ON CONFLICT (id) DO UPDATE SET primary_job = EXCLUDED.primary_job`,
    [
      eid, 'u1', 's1', 1, 'troubleshoot_problem',
      ['hard_water', 'humidity_climate'], ['chelating_frequency'],
      'Hard water residue troubleshooting', ['EL-DTX-1'],
      true, 'catalog_gap', 'Travel chelating sachet',
    ]
  );

  await db.query(
    `INSERT INTO commerce_events(id, event_name, surface, user_id, session_id, execution_id, product_id, product_name, quantity)
     VALUES ($1,'product_shown','advisor_chat','u1','s1',$2,'EL-DTX-1','Curl Detox Shampoo',NULL),
            ($3,'product_clicked','advisor_chat','u1','s1',$2,'EL-DTX-1','Curl Detox Shampoo',NULL),
            ($4,'order_paid','shop','u1','s1',$2,'EL-DTX-1','Curl Detox Shampoo',2)`,
    [randomUUID(), eid, randomUUID(), randomUUID()]
  );

  const jobs = (await db.query('SELECT primary_job, turns::int, unmet_turns::int FROM telemetry_job_summary')).rows;
  check(jobs, [{ primary_job: 'troubleshoot_problem', turns: 1, unmet_turns: 1 }]);

  const themes = (await db.query('SELECT tag_kind, tag, mentions::int FROM telemetry_theme_rollup ORDER BY tag')).rows;
  check(themes.length, 3);

  const gaps = (await db.query('SELECT gap_type, gap_detail, occurrences::int FROM telemetry_unmet_gaps')).rows;
  check(gaps, [{ gap_type: 'catalog_gap', gap_detail: 'Travel chelating sachet', occurrences: 1 }]);

  const funnel = (await db.query('SELECT product_key, shown_count::int, clicked_count::int, purchased_count::int, units_sold::int FROM telemetry_product_funnel')).rows;
  check(funnel, [{ product_key: 'EL-DTX-1', shown_count: 1, clicked_count: 1, purchased_count: 1, units_sold: 2 }]);

  const conv = (await db.query('SELECT COUNT(*)::int AS c FROM telemetry_theme_to_purchase WHERE sessions_purchased = 1')).rows;
  check(conv, [{ c: 3 }]);

  // Verify anon cannot read protected telemetry tables or views
  await db.exec('SET ROLE anon;');
  await rejected('SELECT * FROM conversation_telemetry');
  await rejected('SELECT * FROM commerce_events');
  await rejected('SELECT * FROM telemetry_job_summary');
  await db.exec('RESET ROLE;');

  console.log(`telemetry SQL checks passed (${checks} assertions)`);
} finally {
  await db.close();
}
