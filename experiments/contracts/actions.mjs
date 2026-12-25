export function plan(name, accounts, args) {
  const op = abi.operations.find(a => a.name === name);
  if (!op) throw new RangeError("unknown operation");
  if (Object.keys(accounts).length !== op.accounts.length ||
      Object.keys(args).length !== op.inputs.length) throw new TypeError("unexpected fields");
  const keys = op.accounts.map(r => {
    if (!Object.hasOwn(accounts, r.name) || typeof accounts[r.name] !== "string" ||
        !accounts[r.name]) throw new TypeError(r.name);
    return {pubkey: accounts[r.name], isSigner: r.signer, isWritable: r.access === "write"};
  });
  if (new Set(keys.map(k => k.pubkey)).size !== keys.length) throw new TypeError("duplicate");
  const data = new Uint8Array(op.size);
  data[0] = op.tag;
  for (const {name, kind, offset} of op.inputs) {
    if (!Object.hasOwn(args, name) || typeof args[name] !== "bigint") throw new TypeError(name);
    const width = Number(kind.slice(1));
    const n = args[name];
    const encode = kind[0] === "i" ? BigInt.asIntN : BigInt.asUintN;
    if (encode(width, n) !== n) throw new RangeError(name);
    for (let i = 0; i < width / 8; i++) data[offset+i] = Number((n >> BigInt(i*8)) & 255n);
  }
  return {keys, data};
}

export function instruction(web3, programId, name, accounts, args) {
  const {keys, data} = plan(name, accounts, args);
  return new web3.TransactionInstruction({
    programId: new web3.PublicKey(programId),
    keys: keys.map(k => ({...k, pubkey: new web3.PublicKey(k.pubkey)})),
    data: Buffer.from(data)
  });
}
