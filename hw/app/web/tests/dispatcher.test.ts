import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { canRetry, selectQueueKind } = require("../lib/dispatcher.ts") as typeof import("../lib/dispatcher");
const { mergeByPort, splitUpstreamAddresses } = require("../lib/telemetry.ts") as typeof import("../lib/telemetry");

test("urgent work yields to normal work after four consecutive picks", () => {
  assert.equal(selectQueueKind(true, true, 3), "urgent");
  assert.equal(selectQueueKind(true, true, 4), "normal");
});

test("urgent work continues while no normal work is waiting", () => {
  assert.equal(selectQueueKind(true, false, 50), "urgent");
  assert.equal(selectQueueKind(false, true, 4), "normal");
  assert.equal(selectQueueKind(false, false, 0), null);
});

test("the durable attempt budget permits retries only before attempt three", () => {
  assert.equal(canRetry(1), true);
  assert.equal(canRetry(2), true);
  assert.equal(canRetry(3), false);
  assert.equal(canRetry(4), false);
});

test("X-Upstream failover addresses are kept in response order", () => {
  assert.deepEqual(
    splitUpstreamAddresses(" 127.0.0.1:8001, 127.0.0.1:8002 ,, "),
    ["127.0.0.1:8001", "127.0.0.1:8002"],
  );
  assert.deepEqual(splitUpstreamAddresses(null), []);
});

test("telemetry merges GPU rows by port and uses the latest result for health", () => {
  const now = Date.parse("2026-12-18T03:00:00.000Z");
  const rows = mergeByPort([
    {
      upstream: "127.0.0.1:8001",
      count: 2,
      last_ok_at: new Date(now - 10_000).toISOString(),
      last_fail_at: new Date(now - 20_000).toISOString(),
    },
    {
      upstream: "10.0.0.4:8001",
      count: 3,
      last_ok_at: new Date(now - 5_000).toISOString(),
      last_fail_at: null,
    },
    {
      upstream: "127.0.0.1:8002",
      count: 4,
      last_ok_at: null,
      last_fail_at: new Date(now - 1_000).toISOString(),
    },
  ], now);

  assert.deepEqual(rows, [
    {
      upstream: "127.0.0.1:8001",
      count: 5,
      state: "up",
      last_ok_at: new Date(now - 5_000).toISOString(),
      last_fail_at: new Date(now - 20_000).toISOString(),
    },
    {
      upstream: "127.0.0.1:8002",
      count: 4,
      state: "down",
      last_ok_at: null,
      last_fail_at: new Date(now - 1_000).toISOString(),
    },
  ]);
});

test("an upstream with no recent answer is down while another is active", () => {
  const now = Date.parse("2026-12-18T03:00:00.000Z");
  const rows = mergeByPort([
    {
      upstream: "127.0.0.1:8001",
      count: 1,
      last_ok_at: new Date(now - 31_000).toISOString(),
      last_fail_at: null,
    },
    {
      upstream: "127.0.0.1:8002",
      count: 1,
      last_ok_at: new Date(now - 1_000).toISOString(),
      last_fail_at: null,
    },
  ], now);

  assert.equal(rows[0]?.state, "down");
  assert.equal(rows[1]?.state, "up");
});
