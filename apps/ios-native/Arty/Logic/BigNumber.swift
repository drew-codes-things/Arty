import Foundation

private let limbBits = 32
private let bitsPerByte = 8
private let bytesPerLimb = 4
private let inverseSteps = 5

typealias Limbs = [UInt32]

func limbs(fromBigEndian bytes: [UInt8], count: Int) -> Limbs {
    var made = Limbs(repeating: 0, count: count)
    for (place, byte) in bytes.reversed().enumerated() where place / bytesPerLimb < count {
        made[place / bytesPerLimb] |= UInt32(byte) << UInt32((place % bytesPerLimb) * bitsPerByte)
    }
    return made
}

func bigEndianBytes(_ value: Limbs) -> [UInt8] {
    value.reversed().flatMap { limb in
        (0..<bytesPerLimb).reversed().map { UInt8(truncatingIfNeeded: limb >> UInt32($0 * bitsPerByte)) }
    }
}

func isAtLeast(_ left: Limbs, _ right: Limbs) -> Bool {
    for place in left.indices.reversed() where left[place] != right[place] {
        return left[place] > right[place]
    }
    return true
}

func subtracted(_ left: Limbs, _ right: Limbs) -> Limbs {
    var result = left
    var borrow: UInt64 = 0
    for place in left.indices {
        let taken = UInt64(right[place]) + borrow
        let from = UInt64(left[place])
        borrow = from < taken ? 1 : 0
        result[place] = UInt32(truncatingIfNeeded: from &- taken)
    }
    return result
}

private func doubled(_ value: Limbs, plus bit: UInt32, modulo limit: Limbs) -> Limbs {
    var result = value
    var carry = bit
    for place in value.indices {
        result[place] = (value[place] << 1) | carry
        carry = value[place] >> UInt32(limbBits - 1)
    }
    return carry == 1 || isAtLeast(result, limit) ? subtracted(result, limit) : result
}

func reduced(_ bytes: [UInt8], modulo limit: Limbs) -> Limbs {
    var rest = Limbs(repeating: 0, count: limit.count)
    for byte in bytes {
        for place in (0..<bitsPerByte).reversed() {
            rest = doubled(rest, plus: UInt32((byte >> UInt8(place)) & 1), modulo: limit)
        }
    }
    return rest
}

struct OddModulus {
    let limit: Limbs
    private let negatedInverse: UInt32
    private let squaredRadix: Limbs

    init(_ limit: Limbs) {
        self.limit = limit
        var inverse: UInt32 = limit[0]
        for _ in 0..<inverseSteps { inverse = inverse &* (2 &- limit[0] &* inverse) }
        negatedInverse = 0 &- inverse
        var power = Limbs(repeating: 0, count: limit.count)
        power[0] = 1
        for _ in 0..<(2 * limbBits * limit.count) { power = doubled(power, plus: 0, modulo: limit) }
        squaredRadix = power
    }

    private func montgomeryProduct(_ left: Limbs, _ right: Limbs) -> Limbs {
        let size = limit.count
        var sum = Limbs(repeating: 0, count: size + 2)
        for outer in 0..<size {
            var carry: UInt64 = 0
            let factor = UInt64(right[outer])
            for inner in 0..<size {
                let current = UInt64(sum[inner]) + UInt64(left[inner]) * factor + carry
                sum[inner] = UInt32(truncatingIfNeeded: current)
                carry = current >> UInt64(limbBits)
            }
            let top = UInt64(sum[size]) + carry
            sum[size] = UInt32(truncatingIfNeeded: top)
            sum[size + 1] = UInt32(truncatingIfNeeded: top >> UInt64(limbBits))

            let quotient = UInt64(sum[0] &* negatedInverse)
            carry = (UInt64(sum[0]) + quotient * UInt64(limit[0])) >> UInt64(limbBits)
            for inner in 1..<size {
                let current = UInt64(sum[inner]) + quotient * UInt64(limit[inner]) + carry
                sum[inner - 1] = UInt32(truncatingIfNeeded: current)
                carry = current >> UInt64(limbBits)
            }
            let last = UInt64(sum[size]) + carry
            sum[size - 1] = UInt32(truncatingIfNeeded: last)
            sum[size] = sum[size + 1] &+ UInt32(truncatingIfNeeded: last >> UInt64(limbBits))
        }
        let result = Limbs(sum[0..<size])
        return sum[size] != 0 || isAtLeast(result, limit) ? subtracted(result, limit) : result
    }

    func product(_ left: Limbs, _ right: Limbs) -> Limbs {
        montgomeryProduct(montgomeryProduct(left, right), squaredRadix)
    }

    func power(_ base: Limbs, _ exponent: Limbs) -> Limbs {
        var one = Limbs(repeating: 0, count: limit.count)
        one[0] = 1
        var result = montgomeryProduct(one, squaredRadix)
        let factor = montgomeryProduct(base, squaredRadix)
        for limb in exponent.reversed() {
            for place in (0..<limbBits).reversed() {
                result = montgomeryProduct(result, result)
                if (limb >> UInt32(place)) & 1 == 1 { result = montgomeryProduct(result, factor) }
            }
        }
        return montgomeryProduct(result, one)
    }
}
