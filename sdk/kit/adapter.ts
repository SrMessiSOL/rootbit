/** The example directory contains the Rootbit SDK entry point as sdk.ts. */
import {
  address,
  appendTransactionMessageInstructions,
  compileTransaction,
  createTransactionMessage,
  setTransactionMessageFeePayer,
  setTransactionMessageLifetimeUsingBlockhash,
  type Address,
  type BlockhashLifetimeConstraint,
  type Instruction,
} from '@solana/kit'
import { toKit, type WireInstruction } from './sdk.ts'

/** Use the real address parser. Preserve the narrow, required data and accounts. */
export function kitInstruction(wire: WireInstruction) {
  return toKit<Address>(wire, address) satisfies Instruction
}

/** Compile a legacy message. The application owns the lifetime, payer and signing policy. */
export function compileLegacy(
  payer: Address,
  lifetime: BlockhashLifetimeConstraint,
  instructions: readonly Instruction[],
) {
  const message = createTransactionMessage({ version: 'legacy' })
  const paid = setTransactionMessageFeePayer(payer, message)
  const live = setTransactionMessageLifetimeUsingBlockhash(lifetime, paid)
  return compileTransaction(appendTransactionMessageInstructions(instructions, live))
}
