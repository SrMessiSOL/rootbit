/**
 * A bounded Borsh subset for client instruction bodies and account fields.
 * Every string, vector and top-level message has an explicit limit. Struct
 * fields follow declaration order. Discriminators belong to the caller.
 */
const encoder = new TextEncoder()
// U+FEFF is data in Borsh. Do not remove a leading byte order mark.
const decoder = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true})

function bounded(value: number, max: number) {
  if (!Number.isSafeInteger(value) || value < 0 || value > max)
    throw new RangeError("Borsh integer or length out of range")
  return value
}

function length(value: number) {
  return bounded(value, 0xffff_ffff)
}

class Reader {
  private readonly bytes: Uint8Array
  offset = 0

  constructor(bytes: Uint8Array, maxBytes: number) {
    if (!(bytes instanceof Uint8Array)) throw new TypeError("Expected bytes")
    bounded(bytes.byteLength, length(maxBytes))
    this.bytes = bytes
  }

  get left() { return this.bytes.byteLength - this.offset }

  take(size: number) {
    bounded(size, this.left)
    const start = this.offset
    this.offset += size
    return this.bytes.subarray(start, this.offset)
  }

  view(size: number) {
    const b = this.take(size)
    return new DataView(b.buffer, b.byteOffset, size)
  }
}

class Writer {
  private readonly chunks: Uint8Array[] = []
  private readonly limit: number
  private size = 0

  constructor(maxBytes: number) { this.limit = length(maxBytes) }

  get left() { return this.limit - this.size }

  put(bytes: Uint8Array) {
    bounded(bytes.byteLength, this.left)
    this.size += bytes.byteLength
    this.chunks.push(bytes)
  }

  finish() {
    const result = new Uint8Array(this.size)
    let start = 0
    for (const chunk of this.chunks) {
      result.set(chunk, start)
      start += chunk.length
    }
    return result
  }
}

export interface Codec<T> {
  readonly minimum: number
  read(input: Reader): T
  write(output: Writer, value: T): void
}

export function encode<T>(type: Codec<T>, value: T, maxBytes: number) {
  const out = new Writer(maxBytes)
  type.write(out, value)
  return out.finish()
}

/** Only use for an account with a separate allocation and padding policy. */
export function decodePrefix<T>(type: Codec<T>, bytes: Uint8Array, maxBytes: number) {
  const input = new Reader(bytes, maxBytes)
  const value = type.read(input)
  return {value, bytesRead: input.offset}
}

export function decode<T>(type: Codec<T>, bytes: Uint8Array, maxBytes: number) {
  const {value, bytesRead} = decodePrefix(type, bytes, maxBytes)
  if (bytesRead !== bytes.length) throw new RangeError("Trailing Borsh bytes")
  return value
}

export const u8: Codec<number> = {
  minimum: 1,
  read: input => input.take(1)[0],
  write: (out, value) => out.put(Uint8Array.of(bounded(value, 255)))
}

export const u32: Codec<number> = {
  minimum: 4,
  read: input => input.view(4).getUint32(0, true),
  write(out, value) {
    const bytes = new Uint8Array(4)
    new DataView(bytes.buffer).setUint32(0, length(value), true)
    out.put(bytes)
  }
}

export const u64: Codec<bigint> = {
  minimum: 8,
  read: input => input.view(8).getBigUint64(0, true),
  write(out, value) {
    if (typeof value !== "bigint" || value < 0n || value > 0xffff_ffff_ffff_ffffn)
      throw new RangeError("Expected u64 bigint")
    const bytes = new Uint8Array(8)
    new DataView(bytes.buffer).setBigUint64(0, value, true)
    out.put(bytes)
  }
}

export function utf8(maxBytes: number): Codec<string> {
  length(maxBytes)
  return {
    minimum: 4,
    read(input) {
      const size = bounded(u32.read(input), maxBytes)
      return decoder.decode(input.take(size))
    },
    write(out, value) {
      if (typeof value !== "string") throw new TypeError("Expected a string")
      // UTF-16 length is a lower bound. Enforce the actual byte count too.
      const limit = Math.min(maxBytes, out.left - 4)
      bounded(value.length, limit)
      const bytes = encoder.encode(value)
      bounded(bytes.length, limit)
      if (decoder.decode(bytes) !== value) throw new TypeError("Unpaired UTF-16 surrogate")
      u32.write(out, bytes.length)
      out.put(bytes)
    }
  }
}

export function vector<T>(item: Codec<T>, maxItems: number): Codec<readonly T[]> {
  length(maxItems)
  if (!(item.minimum > 0)) throw new RangeError("Expected nonempty Borsh element")
  return {
    minimum: 4,
    read(input) {
      const count = bounded(u32.read(input), maxItems)
      // Fail before iteration, including for a short input claiming 2^32-1 elements.
      bounded(count, Math.floor(input.left / item.minimum))
      const values: T[] = []
      for (let i = 0; i < count; i++) values.push(item.read(input))
      return values
    },
    write(out, values) {
      if (!Array.isArray(values)) throw new TypeError("Expected an array")
      u32.write(out, bounded(values.length, maxItems))
      bounded(values.length, Math.floor(out.left / item.minimum))
      for (const value of values) item.write(out, value)
    }
  }
}

type Layout = Record<string, Codec<unknown>>
type Fields<L extends Layout> = { [K in keyof L]: ReturnType<L[K]["read"]> }

export function struct<L extends Layout>(fields: L): Codec<Fields<L>> {
  const entries = Object.entries(fields) as [keyof L & string, Codec<unknown>][]
  if (!entries.length || entries.some(([name]) => !/^[a-zA-Z_][a-zA-Z_0-9]*$/.test(name)))
    throw new TypeError("Expected named Borsh fields")
  return {
    minimum: entries.reduce((total, [, field]) => total + field.minimum, 0),
    read(input) {
      return Object.fromEntries(entries.map(([name, field]) => [name, field.read(input)])) as Fields<L>
    },
    write(out, value) {
      if (!value || typeof value !== "object" || Object.keys(value).length !== entries.length)
        throw new TypeError("Unexpected Borsh fields")
      for (const [name, field] of entries) {
        if (!Object.prototype.hasOwnProperty.call(value, name)) throw new TypeError("Missing Borsh field")
        field.write(out, value[name])
      }
    }
  }
}
