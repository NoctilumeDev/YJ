// A teaching experiment on the original checker reply and controlled pairs.
// The input protocol for this experiment is deliberately limited to the fixtures.
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

const decimalInteger = /^(?:0|-?[1-9][0-9]*)$/;
const exactText = v => typeof v === "string" && decimalInteger.test(v) && !v.includes("\n");
const pairOf = obj => obj?.facts?.pair;
const pairText = (a, b) => ({ a: String(a), b: String(b) });

function readTokens(raw) {
  // The reviver receives the numeric token before the rounded Number is reused.
  const parsed = JSON.parse(raw, (_key, value, context) => {
    if (typeof value !== "number") return value;
    if (!context || typeof context.source !== "string") {
      throw new Error("This experiment needs a JSON reviver with access to the source token");
    }
    return exactText(context.source) ? BigInt(context.source) : undefined;
  });
  const pair = pairOf(parsed);
  return typeof pair?.a === "bigint" && typeof pair?.b === "bigint" ? pair : null;
}

function readText(raw) {
  // This explicit string format is private to the exercise.
  const data = JSON.parse(raw);
  if (!data || data.format !== "integer-text/1" || data.scale !== "1e-16"
      || !exactText(data.a) || !exactText(data.b)) return null;
  return { a: BigInt(data.a), b: BigInt(data.b) };
}

function observe(raw) {
  const digest = createHash("sha256").update(raw).digest("hex");
  const exact = readTokens(raw);
  if (exact === null) return { digest, status: "UNAVAILABLE" };
  const { a, b } = pairOf(JSON.parse(raw));
  const envelope = JSON.stringify({
    format: "integer-text/1", scale: "1e-16", ...pairText(exact.a, exact.b),
  });
  const returned = readText(envelope);
  return {
    digest, status: "OBSERVED",
    number: { equal: a === b, serialized: JSON.stringify({ a, b }),
              safe: [Number.isSafeInteger(a), Number.isSafeInteger(b)] },
    late: { equal: BigInt(a) === BigInt(b), values: pairText(BigInt(a), BigInt(b)) },
    original: { equal: exact.a === exact.b, values: pairText(exact.a, exact.b) },
    transfer: { envelope, equal: returned.a === returned.b, values: pairText(returned.a, returned.b) },
    displayAsNumber: pairText(Number(returned.a), Number(returned.b)),
  };
}

const request = process.argv[2] === "--batch"
  ? JSON.parse(readFileSync(0, "utf8"))
  : { records: [readFileSync(new URL("fixture/response.json", import.meta.url), "utf8")], transfers: [] };
const records = request.records.map(observe);
const acceptedText = request.transfers.map(raw => readText(raw) !== null);
console.log(JSON.stringify({ node: process.version, records, acceptedText }, null, 2));
