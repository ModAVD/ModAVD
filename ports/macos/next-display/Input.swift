import AppKit

extension MetalCanvas: NSTextInputClient {
    static let keysByCode: [UInt16: Int] =
        [
            0: 30, 1: 31, 2: 32, 3: 33, 4: 35, 5: 34, 6: 44, 7: 45, 8: 46, 9: 47, 11: 48, 12: 16, 13: 17,
            14: 18, 15: 19,
            16: 21, 17: 20, 18: 2, 19: 3, 20: 4, 21: 5, 22: 7, 23: 6, 24: 13, 25: 10, 26: 8, 27: 12, 28: 9,
            29: 11, 30: 27,
            31: 24, 32: 22, 33: 26, 34: 23, 35: 25, 36: 28, 37: 38, 38: 36, 39: 40, 40: 37, 41: 39, 42: 43,
            43: 51,
            44: 53, 45: 49, 46: 50, 47: 52, 48: 15, 49: 57, 50: 41, 51: 14, 53: 158, 56: 42, 58: 56, 59: 29,
            60: 54,
            61: 100, 62: 97, 76: 28, 115: 102, 116: 104, 117: 111, 119: 107, 121: 109, 123: 105, 124: 106,
            125: 108, 126: 103,
        ]
    func mouse(_ e: NSEvent, action: Int) {
        let local = convert(e.locationInWindow, from: nil)
        caretPos = local
        guard let (x, y) = Projection.backingPixel(local, in: bounds, size: activeSize) else {
            releaseTouch()
            return
        }
        sendBacking(x: x, y: y, action: action, transform: viewport)
    }
    func sendBacking(x: Int, y: Int, action: Int, transform g: Projection) {
        guard live, owner?.active == true else { return }
        if action == 0 && touchPoint != nil { releaseTouch() }
        if action != 0 && touchPoint == nil { return }
        guard let p = g.place(x, y) else {
            #if ND_TESTING
                ignored += 1
            #endif
            if action != 0 { releaseTouch() }
            return
        }
        #if ND_TESTING
            pointEvents += 1
        #endif
        owner?.sendTouch(p.0, p.1, action == 2 ? 0 : 512, g)
        touchPoint = action == 2 ? nil : (p.0, p.1)
    }
    func releaseTouch() {
        guard let p = touchPoint else { return }
        owner?.sendTouch(p.0, p.1, 0, viewport)
        touchPoint = nil
    }
    func releaseKey(_ e: NSEvent) {
        if let finger = heldContacts.removeValue(forKey: e.keyCode) {
            owner?.sendContacts([finger.released], viewport)
            updateKeyHints()
            return
        }
        if let code = keys.removeValue(forKey: e.keyCode) { owner?.sendKey(code, false, viewport.epoch) }
    }
    func releaseAll() {
        releaseTouch()
        endGesture()
        releaseMappings()
        for k in keys.values { owner?.sendKey(k, false, viewport.epoch) }
        keys.removeAll()
        if hasMarkedText() {
            clearMarked()
            inputContext?.discardMarkedText()
        }
    }
    func press(_ e: NSEvent) {
        if e.modifierFlags.contains(.command) { return }
        guard live, owner?.active == true else { return }
        if isEditing {
            interpretKeyEvents([e])
            return
        }
        if mappingNext {
            if !e.isARepeat { assignKey(e) }
            return
        }
        if let target = keyTargets[e.keyCode] {
            guard !e.isARepeat, heldContacts[e.keyCode] == nil,
                  let point = target.contact(in: viewport) else { return }
            heldContacts[e.keyCode] = point
            owner?.sendContacts([point], viewport)
            updateKeyHints()
            return
        }
        if let code = Self.keysByCode[e.keyCode], !e.isARepeat, keys[e.keyCode] == nil {
            keys[e.keyCode] = code
            owner?.sendKey(code, true, viewport.epoch)
        }
    }
    func modifiers(_ e: NSEvent) {
        guard live, owner?.active == true, !isEditing else { return }
        // AppKit can consume the keyUp of an ordinary key held across a
        // Command shortcut. Keep physical modifiers until their own release.
        if e.modifierFlags.contains(.command) {
            releaseMappings()
            for (key, code) in keys where modifierDown(key, e.modifierFlags, held: true) == nil {
                keys.removeValue(forKey: key)
                owner?.sendKey(code, false, viewport.epoch)
            }
        }
        guard let code = Self.keysByCode[e.keyCode] else { return }
        guard let down = modifierDown(e.keyCode, e.modifierFlags, held: keys[e.keyCode] != nil) else { return }
        if down && keys[e.keyCode] == nil {
            keys[e.keyCode] = code
            owner?.sendKey(code, true, viewport.epoch)
        } else if !down {
            releaseKey(e)
        }
    }
    func hasMarkedText() -> Bool { marked.length > 0 }
    func markedRange() -> NSRange {
        hasMarkedText()
            ? NSRange(location: 0, length: marked.length) : NSRange(location: NSNotFound, length: 0)
    }
    func selectedRange() -> NSRange { hasMarkedText() ? selection : NSRange(location: 0, length: 0) }
    func validAttributesForMarkedText() -> [NSAttributedString.Key] {
        [.underlineStyle, .markedClauseSegment]
    }
    func setMarkedText(_ value: Any, selectedRange r: NSRange, replacementRange: NSRange) {
        guard live, isEditing, owner?.active == true else { return }
        let a = (value as? NSAttributedString) ?? NSAttributedString(string: value as? String ?? "")
        marked.setAttributedString(a)
        let p = r.location == NSNotFound ? a.length : min(r.location, a.length)
        selection = NSRange(location: p, length: min(r.length, a.length - p))
        #if ND_TESTING
            preedits += 1
        #endif
        cursorHint?(marked.string)
        inputContext?.invalidateCharacterCoordinates()
    }
    func clearMarked() {
        marked.mutableString.setString("")
        selection = NSRange(location: NSNotFound, length: 0)
        cursorHint?("")
    }
    func unmarkText() { clearMarked() }
    func attributedSubstring(forProposedRange range: NSRange, actualRange: NSRangePointer?)
        -> NSAttributedString?
    {
        guard hasMarkedText(), range.location != NSNotFound, range.location <= marked.length else {
            return nil
        }
        let valid = NSIntersectionRange(range, NSRange(location: 0, length: marked.length))
        actualRange?.pointee = valid
        return marked.attributedSubstring(from: valid)
    }
    func characterIndex(for point: NSPoint) -> Int { hasMarkedText() ? selection.location : NSNotFound }
    func firstRect(forCharacterRange range: NSRange, actualRange: NSRangePointer?) -> NSRect {
        guard let w = window else { return .zero }
        actualRange?.pointee = hasMarkedText() ? markedRange() : NSRange(location: 0, length: 0)
        let x = caretPos == .zero ? bounds.midX : min(max(caretPos.x, 2), bounds.width - 2)
        let y = caretPos == .zero ? bounds.midY : min(max(caretPos.y, 2), bounds.height - 24)
        return w.convertToScreen(convert(NSRect(x: x, y: y, width: 2, height: 20), to: nil))
    }
    func insertText(_ text: Any, replacementRange: NSRange) {
        let t = (text as? NSAttributedString)?.string ?? (text as? String ?? "")
        clearMarked()
        guard isEditing, live, owner?.active == true, !t.isEmpty, !t.utf8.contains(0), t.utf8.count <= 1024
        else { return }
        #if ND_TESTING
            imeCommits += 1
        #endif
        owner?.commitText(t, viewport.epoch)
    }
    func selectorCommand(_ sel: Selector) {
        switch NSStringFromSelector(sel) {
        case "cancelOperation:":
            if hasMarkedText() {
                #if ND_TESTING
                    imeCancel += 1
                #endif
                clearMarked()
                inputContext?.discardMarkedText()
            } else {
                owner?.tapKey(158)
            }
        case "deleteBackward:": owner?.tapKey(14)
        case "insertNewline:": owner?.tapKey(28)
        case "insertTab:": owner?.tapKey(15)
        case "moveLeft:": owner?.tapKey(105)
        case "moveRight:": owner?.tapKey(106)
        case "moveUp:": owner?.tapKey(103)
        case "moveDown:": owner?.tapKey(108)
        default: break
        }
    }
}
