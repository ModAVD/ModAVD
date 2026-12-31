import AppKit
import Foundation

// Every input source has its own identifier. The mouse uses 0, mapped keys
// use 1...7 and trackpad gestures use 8 and 9 on the same Android display.
extension NDContact {
    var released: NDContact { NDContact(id: id, x: x, y: y, pressure: 0) }
}

extension Projection {
    func contact(_ id: Int32, _ x: Double, _ y: Double) -> NDContact? {
        guard x.isFinite, y.isFinite, x >= 0, y >= 0, x < 1, y < 1,
              let p = place(box.x + Int(x * Double(box.w)), box.y + Int(y * Double(box.h))) else { return nil }
        return NDContact(id: id, x: Int32(p.0), y: Int32(p.1), pressure: 512)
    }
}

struct TouchGesture {
    var x, y: Double
    var radius: Double?
    var fingers = [NDContact]()

    // Keep both contacts in the visible image. Out-of-bounds inputs never
    // start a gesture and the guest receives only natural panel coordinates.
    init(x: Double, y: Double, zoom: Bool) {
        self.x = zoom ? max(0.16, min(x, 0.84)) : x
        self.y = y
        radius = zoom ? 0.10 : nil
    }
    mutating func advance(dx: Double, dy: Double, zoom: Double, in g: Projection) -> [NDContact] {
        guard dx.isFinite, dy.isFinite, zoom.isFinite else { return [] }
        if let r = radius {
            let limit = min(x, 1 - x) - 0.001
            let next = max(0.02, min(r + zoom * 0.22, limit))
            guard let a = g.contact(8, x - next, y), let b = g.contact(9, x + next, y) else { return [] }
            radius = next
            fingers = [a, b]
        } else {
            x = min(max(0.001, x + dx), 0.999)
            y = min(max(0.001, y + dy), 0.999)
            guard let point = g.contact(8, x, y) else { return [] }
            fingers = [point]
        }
        return fingers
    }
}

struct KeyTarget {
    let id: Int32
    let label: String
    let x, y: Double
    func contact(in g: Projection) -> NDContact? { g.contact(id, x, y) }
}

final class KeyHints: NSView {
    var hints = [(String, NSPoint, Bool)]()
    override var isFlipped: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func draw(_ dirtyRect: NSRect) {
        for (text, at, down) in hints {
            let labels: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
                .foregroundColor: down ? NSColor.black : NSColor.white,
            ]
            let size = text.size(withAttributes: labels)
            let width = max(25, size.width + 12)
            let box = NSRect(x: at.x - width / 2, y: at.y - 12, width: width, height: 24)
            let path = NSBezierPath(roundedRect: box, xRadius: 7, yRadius: 7)
            (down ? NSColor.systemMint : NSColor.black.withAlphaComponent(0.62)).setFill()
            path.fill()
            NSColor.white.withAlphaComponent(0.62).setStroke()
            path.stroke()
            text.draw(at: NSPoint(x: at.x - size.width / 2, y: at.y - size.height / 2), withAttributes: labels)
        }
    }
}

extension MetalCanvas {
    private func normalized(_ location: NSPoint) -> (Double, Double)? {
        let local = convert(location, from: nil)
        guard let (x, y) = Projection.backingPixel(local, in: bounds, size: activeSize),
              viewport.box.hit(x, y) else { return nil }
        let box = viewport.box
        return ((Double(x - box.x) + 0.5) / Double(box.w), (Double(y - box.y) + 0.5) / Double(box.h))
    }
    func endGesture() {
        gestureEnd?.cancel()
        gestureEnd = nil
        if let state = gestureState { owner?.sendContacts(state.fingers.map { $0.released }, viewport) }
        gestureState = nil
    }
    func handleScroll(_ event: NSEvent) {
        // Android touch-only images discard injectWheel. Deliver a short
        // swipe instead. Android supplies the fling after the finger lifts.
        guard event.momentumPhase.isEmpty else { return }
        let zoom = event.modifierFlags.contains(.option)
        let speed = (event.hasPreciseScrollingDeltas ? 1.0 : 28.0) * scaling
        let w = Double(max(1, viewport.box.w)), h = Double(max(1, viewport.box.h))
        let x = Double(event.scrollingDeltaX) * speed / w
        let y = Double(event.scrollingDeltaY) * speed / h
        gesture(event, dx: x, dy: y, zoom: zoom ? y * 2 : nil)
    }
    func handlePinch(_ event: NSEvent) {
        gesture(event, dx: 0, dy: 0, zoom: Double(event.magnification))
    }
    private func gesture(_ event: NSEvent, dx: Double, dy: Double, zoom: Double?) {
        guard live, owner?.active == true, touchPoint == nil, !mappingNext,
              !event.phase.contains(.cancelled), dx.isFinite, dy.isFinite, (zoom ?? 0).isFinite,
              let (x, y) = normalized(event.locationInWindow) else {
            endGesture()
            return
        }
        let ended = event.phase.contains(.ended)
        if event.phase.contains(.began) || (gestureState?.radius != nil) != (zoom != nil) { endGesture() }
        if dx == 0 && dy == 0 && (zoom ?? 0) == 0 {
            if ended { endGesture() }
            return
        }
        var state = gestureState ?? TouchGesture(x: x, y: y, zoom: zoom != nil)
        if state.fingers.isEmpty {
            owner?.sendContacts(state.advance(dx: 0, dy: 0, zoom: 0, in: viewport), viewport)
        }
        let points = state.advance(dx: dx, dy: dy, zoom: zoom ?? 0, in: viewport)
        owner?.sendContacts(points, viewport)
        gestureState = state
        if ended { endGesture(); return }
        gestureEnd?.cancel()
        let item = DispatchWorkItem { [weak self] in self?.endGesture() }
        gestureEnd = item
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(140), execute: item)
    }
    func assignKey(_ event: NSEvent) {
        mappingNext = false
        cursorHint?("")
        if event.keyCode == 53 { return }
        let used = Set(keyTargets.values.map { $0.id })
        guard let window, let (x, y) = normalized(window.mouseLocationOutsideOfEventStream),
              let id = keyTargets[event.keyCode]?.id ?? (Int32(1)...7).first(where: { !used.contains($0) }),
              let label = event.charactersIgnoringModifiers?.uppercased(), label.count == 1,
              label.range(of: "^[A-Z0-9]$", options: .regularExpression) != nil else {
            NSSound.beep()
            return
        }
        keyTargets[event.keyCode] = KeyTarget(id: id, label: label, x: x, y: y)
        updateKeyHints()
    }
    func releaseMappings() {
        if mappingNext { cursorHint?("") }
        mappingNext = false
        if !heldContacts.isEmpty {
            owner?.sendContacts(heldContacts.values.map { $0.released }, viewport)
            heldContacts.removeAll()
            updateKeyHints()
        }
    }
    func updateKeyHints() {
        let box = viewport.box
        guard !isEditing, !keyTargets.isEmpty, box.w > 0, box.h > 0 else {
            keyHints.removeFromSuperview()
            return
        }
        if keyHints.superview == nil { addSubview(keyHints) }
        keyHints.frame = bounds
        keyHints.hints = keyTargets.map { key, point in
            let at = NSPoint(x: (Double(box.x) + point.x * Double(box.w)) / scaling,
                             y: (Double(box.y) + point.y * Double(box.h)) / scaling)
            return (point.label, at, heldContacts[key] != nil)
        }
        keyHints.needsDisplay = true
    }
}
