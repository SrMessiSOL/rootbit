import {bls12_381} from './artifacts/vectors/node_modules/@noble/curves/bls12-381.js'
import {createHash} from 'node:crypto'
// Reproduce the pinned example's public interoperability vector only.
const bls=bls12_381.shortSignatures
const keys=[1,2,3].map(i=>bls.keygen(createHash('sha512').update('signer '+i).digest().subarray(0,48)))
const dst='BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_POP_'
const hashed=bls.hash(new TextEncoder().encode('approve proposal #42'),dst)
const signature=bls.aggregateSignatures(keys.map(k=>bls.sign(hashed,k.secretKey)))
console.log(Buffer.concat([signature,hashed.negate(),...keys.map(k=>k.publicKey)].map(p=>p.toBytes(false))).toString('hex'))
