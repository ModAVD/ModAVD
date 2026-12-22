import AppKit
import IOKit.hidsystem

func checkModifierEvents(_ send: (UInt16, NSEvent.ModifierFlags) -> Set<UInt16>) -> Int {
    var count = 0
    let pairs: [(UInt16, UInt16, NSEvent.ModifierFlags, UInt, UInt)] = [
        (56, 60, .shift, UInt(NX_DEVICELSHIFTKEYMASK), UInt(NX_DEVICERSHIFTKEYMASK)),
        (58, 61, .option, UInt(NX_DEVICELALTKEYMASK), UInt(NX_DEVICERALTKEYMASK)),
        (59, 62, .control, UInt(NX_DEVICELCTLKEYMASK), UInt(NX_DEVICERCTLKEYMASK)),
    ]
    for (l, r, group, left, right) in pairs {
        for (a, b, x, y) in [(l, r, left, right), (r, l, right, left)] {
            for synthetic in [true, false] {
                for (key, mask, held) in [(a, x, [a]), (b, x | y, [a, b]), (a, y, [b]), (b, 0, [])] {
                    var flags: NSEvent.ModifierFlags = mask == 0 ? [] : group
                    if !synthetic { flags.formUnion(.init(rawValue: mask)) }
                    precondition(send(key, flags) == Set(held), "modifier event \(count + 1)")
                    count += 1
                }
            }
        }
    }
    return count
}
