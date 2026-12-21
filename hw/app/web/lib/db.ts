import { Pool, type PoolClient, type PoolConfig, type QueryResult, type QueryResultRow } from "pg";
import { hashPassword } from "./password";
import { schemaSQL } from "./schema";

const globalForPool = globalThis as typeof globalThis & { vocPool?: Pool };
const poolConfig: PoolConfig = {
  connectionString: process.env.DATABASE_URL,
  max: Number(process.env.DB_POOL_MAX ?? 20),
  idleTimeoutMillis: 30_000,
  connectionTimeoutMillis: 5_000,
};

export const pool = globalForPool.vocPool ?? new Pool(poolConfig);
if (process.env.NODE_ENV !== "production") globalForPool.vocPool = pool;

export function query<R extends QueryResultRow = QueryResultRow>(
  text: string,
  values?: readonly unknown[],
): Promise<QueryResult<R>> {
  return pool.query<R>(text, values ? [...values] : undefined);
}

export async function tx<T>(work: (client: PoolClient) => Promise<T>): Promise<T> {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const result = await work(client);
    await client.query("COMMIT");
    return result;
  } catch (error) {
    try {
      await client.query("ROLLBACK");
    } catch {
      // Preserve the original transaction error.
    }
    throw error;
  } finally {
    client.release();
  }
}

const testAccounts = [
  { username: "staff1", role: "staff", unitCode: "U1" },
  { username: "staff2", role: "staff", unitCode: "U2" },
  { username: "reviewer1", role: "reviewer", unitCode: null },
  { username: "admin1", role: "admin", unitCode: null },
] as const;

/** Apply the schema and provision the documented local accounts exactly once at a time. */
export async function migrate(): Promise<void> {
  const mode = process.env.AI_MODE ?? "mock";
  let initialPassword: string;
  if (mode === "mock") {
    initialPassword = "Hw-test-pass";
  } else if (mode === "gpu") {
    initialPassword = process.env.APP_PASSWORD?.trim() ?? "";
    if (!initialPassword) {
      throw new Error("AI_MODE=gpu requires APP_PASSWORD to be set before database migration.");
    }
  } else {
    throw new Error(`Unsupported AI_MODE '${mode}'; expected 'mock' or 'gpu'.`);
  }

  const client = await pool.connect();
  let locked = false;
  try {
    // Session lock spans schema changes and account seeding, including their commits.
    await client.query("SELECT pg_advisory_lock($1, $2)", [74, 303]);
    locked = true;
    await client.query("BEGIN");
    await client.query(schemaSQL);
    await client.query(
      `INSERT INTO units (code, name) VALUES ('U1', 'ทีม Facebook'), ('U2', 'ทีม LINE')
       ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name`,
    );
    for (const account of testAccounts) {
      const passwordHash = await hashPassword(initialPassword);
      await client.query(
        `INSERT INTO users (username, password_hash, role, unit_code)
         VALUES ($1, $2, $3, $4)
         ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash,
           role = EXCLUDED.role, unit_code = EXCLUDED.unit_code`,
        [account.username, passwordHash, account.role, account.unitCode],
      );
    }
    await client.query(
      `INSERT INTO dispatcher_state (id) VALUES (1) ON CONFLICT (id) DO NOTHING`,
    );
    await client.query("COMMIT");
  } catch (error) {
    try {
      await client.query("ROLLBACK");
    } catch {
      // Keep the migration error as the one reported to the caller.
    }
    throw error;
  } finally {
    if (locked) {
      try {
        await client.query("SELECT pg_advisory_unlock($1, $2)", [74, 303]);
      } finally {
        client.release();
      }
    } else {
      client.release();
    }
  }
}

export async function closePool(): Promise<void> {
  await pool.end();
}
