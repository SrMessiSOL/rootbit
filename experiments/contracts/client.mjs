import * as wire from "./wire.mjs";

export function instruction(web3, programId, accounts, operation, args = {}) {
  const op = contract.operations.find(x => x.name === operation);
  if (!op) throw new RangeError("unknown operation");
  if (Object.keys(args).length !== contract.parameters.length) throw new TypeError("arguments");
  const raw = {action: op.tag};
  for (const {name, type, parts} of contract.parameters) {
    if (!Object.hasOwn(args, name)) throw new TypeError(name);
    const v = args[name];
    if (typeof v !== "bigint" && !Number.isSafeInteger(v)) throw new TypeError(name);
    const width = Number(type.slice(1));
    const signed = type.startsWith("i");
    const n = BigInt(v);
    const limit = 1n << BigInt(width - Number(signed));
    if (n < (signed ? -limit : 0n) || n >= limit) throw new RangeError(name);
    const unit = width / parts.length;
    let bits = BigInt.asUintN(width, n);
    for (const part of parts) {
      raw[part] = BigInt.asUintN(unit, bits);
      bits >>= BigInt(unit);
    }
  }
  const ix = wire.instruction(web3, programId, accounts, raw);
  for (const [i, account] of contract.wire.accounts.entries()) {
    ix.keys[i].isSigner = op.signers.includes(account.name);
  }
  return ix;
}
