import AppKit
import IOKit.hidsystem

// A synthetic flagsChanged may contain only the pair's shared flag.
// In that case the event identifies the physical key that changed.
func modifierDown(_ key: UInt16, _ flags: NSEvent.ModifierFlags, held: Bool) -> Bool? {
    let group: NSEvent.ModifierFlags
    let left: UInt
    let right: UInt
    let isLeft: Bool
    switch key {
    case 56, 60:
        (group, left, right, isLeft) = (
            .shift, UInt(NX_DEVICELSHIFTKEYMASK), UInt(NX_DEVICERSHIFTKEYMASK), key == 56
        )
    case 58, 61:
        (group, left, right, isLeft) = (.option, UInt(NX_DEVICELALTKEYMASK), UInt(NX_DEVICERALTKEYMASK), key == 58)
    case 59, 62:
        (group, left, right, isLeft) = (
            .control, UInt(NX_DEVICELCTLKEYMASK), UInt(NX_DEVICERCTLKEYMASK), key == 59
        )
    default: return nil
    }
    if flags.rawValue & (left | right) != 0 {
        return flags.rawValue & (isLeft ? left : right) != 0
    }
    return flags.contains(group) && !held
}
