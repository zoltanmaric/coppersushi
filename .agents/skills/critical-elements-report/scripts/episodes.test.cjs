const test = require("node:test");
const assert = require("node:assert/strict");
const { plan } = require("./episodes.cjs");

const map = (quarter, ref = "DE") =>
  `https://coppersushi.121gigawatts.org/cnec/2026-12-30?interval=${quarter}&reference=${ref}`;

test("selected and plain views can share a quarter without leaking a selection", () => {
  const [line, plain] = plan([
    map(28) + "&constraint=11TD2L000000003L",
    map(28),
  ]);
  assert.equal(line.id, "11TD2L000000003L");
  assert.equal(line.overview.href, map(28));
  assert.equal(plain.id, null);
  assert.equal(plain.hold, line.hold);
});

test("hold both ends of a run and every isolated reversal", () => {
  const views = plan([
    map(71) + "&constraint=30T-ROSI400AT--1",
    map(72),
    map(73),
    map(74),
    map(75, "HU"),
    map(77, "HU"),
    map(78, "HU"),
  ]);
  assert.deepEqual(
    views.map((v) => v.hold),
    [130, 130, 40, 130, 130, 130, 130],
  );
});

test("Polish cap requires PL even beside plain views", () => {
  const cap = "&constraint=cap%3APL";
  assert.throws(() => plan([map(1), map(2) + cap]));
  assert.equal(plan([map(2, "PL") + cap])[0].id, "cap:PL");
});

test("reject malformed links and day changes before recording", () => {
  for (const bad of [
    map(-1),
    map(2, ""),
    map(1) + "&constraint=",
    map(3).replace("12-30", "12-31"),
    map(3).replace(".org", ".org.invalid"),
  ])
    assert.throws(() => plan([map(0), bad]));
  assert.throws(() => plan([]));
});
