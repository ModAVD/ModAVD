import AppKit
import Foundation
import QuartzCore

extension Projection {
    var fixtureSize: (Int, Int) { width > height ? (871, 507) : (489, 817) }
}

// Local validation driver. Accept a fixed vocabulary on the inherited pipe, never a network port.
extension DisplayApp {
    func summary() -> DataRow {
        var s = canvas.meter.summary()
        let v = canvas.viewport
        let r = nd_resources()
        let b = v.box
        let fields: DataRow = [
            "scale": win.backingScaleFactor, "refresh": win.screen?.maximumFramesPerSecond ?? 0,
            "visible": canvas.visibleForPresentation, "occluded": canvas.occluded,
            "redraw_retries": canvas.retries,
            "backing": [Int(canvas.activeSize.width), Int(canvas.activeSize.height)],
            "box": [b.x, b.y, b.w, b.h], "dimensions": [v.width, v.height], "rot": v.rot, "cw": v.cw,
            "epoch": v.epoch, "geometry": v.geometry, "seq": v.seq, "events": events, "fail": failures,
            "ime_rc": commitResult, "code": errorCode, "brew": r.brew, "active": active,
            "points": canvas.pointEvents, "ignored": canvas.ignored, "held": canvas.touchPoint != nil,
            "keys": canvas.keys.count, "editing": canvas.isEditing, "marked": canvas.hasMarkedText(),
            "preedits": canvas.preedits, "commits": canvas.imeCommits, "cancels": canvas.imeCancel,
            "new_stream_ms": round3(firstAfterConnect), "phys_mib": round3(Double(r.footprint) / 1_048_576),
        ]
        s.merge(fields) { _, v in v }
        if let ptr = session {
            let a = nd_stats(ptr)
            s["stale"] = a.duplicates
            s["incoming_rot"] = a.latest_rot
            s["incoming_seq"] = a.latest_seq
            s["orientation_resubscribe"] = angleRefreshes
            s["hint"] = a.hint
            s["received"] = a.received
            s["valid"] = a.valid
            s["bad"] = a.invalid
            s["first_seq"] = a.first_seq
            s["state"] = a.state
            s["seq_gaps"] = a.gaps
            s["ended"] = a.reason
            s["booted"] = a.booted
            s["auth_denied"] = a.auth_refused
        }
        return s
    }
    // No session exists during --probe. Exercise the actual NSResponder path
    // without injecting keys into any guest or synthesizing system input.
    func probeModifiers() -> Int {
        precondition(session == nil && !active && !canvas.live && canvas.keys.isEmpty)
        active = true
        canvas.live = true
        defer {
            active = false
            canvas.live = false
        }
        func flagsChanged(_ key: UInt16, _ flags: NSEvent.ModifierFlags) -> Set<UInt16> {
            let event = NSEvent.keyEvent(
                with: .flagsChanged, location: .zero, modifierFlags: flags, timestamp: clockNow(),
                windowNumber: win.windowNumber, context: nil, characters: "",
                charactersIgnoringModifiers: "", isARepeat: false, keyCode: key)!
            canvas.flagsChanged(with: event)
            return Set(canvas.keys.keys)
        }
        let count = checkModifierEvents(flagsChanged)
        for command: UInt16 in [55, 54] {
            precondition(flagsChanged(56, .shift) == [56])
            for key: UInt16 in [0, 1] {
                let down = NSEvent.keyEvent(
                    with: .keyDown, location: .zero, modifierFlags: .shift, timestamp: clockNow(),
                    windowNumber: win.windowNumber, context: nil, characters: "A",
                    charactersIgnoringModifiers: "a", isARepeat: false, keyCode: key)!
                canvas.keyDown(with: down)
            }
            precondition(Set(canvas.keys.keys) == [0, 1, 56])
            precondition(flagsChanged(command, [.command, .shift]) == [56])
            // AppKit swallows both ordinary releases.
            precondition(flagsChanged(command, .shift) == [56])
            precondition(flagsChanged(56, []).isEmpty)
        }
        return count
    }

    // Exercise actual window positions, including a drag out of the canvas.
    // A pair of inverse view conversions can round-trip a point above the view.
    func probePointer() {
        precondition(session == nil && !active && !canvas.live)
        let w = Int(canvas.activeSize.width)
        let h = Int(canvas.activeSize.height)
        precondition(w > 1 && h > 1)
        let saved = canvas.viewport
        active = true
        canvas.live = true
        canvas.viewport = Projection(width: w, height: h, box: Box(w: w, h: h))
        defer {
            canvas.releaseTouch()
            canvas.viewport = saved
            canvas.live = false
            active = false
            canvas.pointEvents = 0
            canvas.ignored = 0
        }
        mouseEvent(0, 0, 0)
        precondition(canvas.touchPoint?.0 == 0 && canvas.touchPoint?.1 == 0)
        mouseEvent(w - 1, h - 1, 1)
        precondition(canvas.touchPoint?.0 == w - 1 && canvas.touchPoint?.1 == h - 1)
        mouseEvent(w - 1, h - 1, 2)
        precondition(canvas.touchPoint == nil && canvas.pointEvents == 3)
        mouseEvent(w / 2, h / 2, 0)
        mouseEvent(w / 2, -1, 1)
        precondition(canvas.touchPoint == nil && canvas.pointEvents == 4)

        for turn in 0...3 {
            var g = canvas.viewport
            g.rot = turn
            var pinch = TouchGesture(x: 0.5, y: 0.5, zoom: true)
            let pair = pinch.advance(dx: 0, dy: 0, zoom: 0.3, in: g)
            precondition(pair.map { $0.id } == [8, 9] && pair.allSatisfy { $0.pressure > 0 })
            precondition(pair[0].x != pair[1].x || pair[0].y != pair[1].y)
            precondition(pair.allSatisfy { $0.released.pressure == 0 && $0.id == $0.released.id })
            var swipe = TouchGesture(x: 0.5, y: 0.5, zoom: false)
            precondition(swipe.advance(dx: 0, dy: -2, zoom: 0, in: g).count == 1)
            precondition(swipe.advance(dx: 0, dy: .infinity, zoom: 0, in: g).isEmpty)
            precondition(g.contact(1, -0.01, 0.5) == nil && g.contact(1, 0.5, 1) == nil)
            canvas.gestureState = pinch
            canvas.keyTargets[0] = KeyTarget(id: 1, label: "A", x: 0.2, y: 0.2)
            let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [],
                timestamp: clockNow(), windowNumber: win.windowNumber, context: nil,
                characters: "a", charactersIgnoringModifiers: "a", isARepeat: false, keyCode: 0)!
            canvas.keyDown(with: event)
            precondition(canvas.keys.isEmpty && canvas.heldContacts[0]?.id == 1)
            canvas.releaseAll()
            precondition(canvas.gestureState == nil && canvas.heldContacts.isEmpty)
            clearMappings()
        }
    }

    func runProbe() {
        let modifiers = probeModifiers()
        probePointer()
        let previous = label.stringValue
        inputCompleted(1, text: true, epoch: canvas.viewport.epoch)
        active = true
        inputCompleted(1, text: false, epoch: canvas.viewport.epoch + 1)
        active = false
        precondition(label.stringValue == previous && events == 0 && failures == 0)
        canvas.probeRejectedFrames()
        canvas.probeMissingDrawable()
        precondition(canvas.meter.begin(NDStats()))
        precondition(!canvas.meter.begin(NDStats()))
        var n = 0
        probeTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 50.0, repeats: true) { [weak self] t in
            guard let self, !closing else {
                t.invalidate()
                return
            }
            n += 1
            if n <= 44 {
                canvas.drawProbe(n)
                return
            }
            t.invalidate()
            probeTimer = nil
            let accepted = canvas.meter.end(NDStats()) { stats in
                guard !self.closing else { return }
                writeReport(["probe": self.summary(), "sample": stats, "modifier_events": modifiers])
                self.finish()
            }
            precondition(accepted && !canvas.meter.begin(NDStats()))
            precondition(!canvas.meter.end(NDStats()) { _ in preconditionFailure("duplicate end") })
        }
    }
    func listen() {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            while let line = readLine() {
                guard line.utf8.count <= 80 else {
                    DispatchQueue.main.async { writeReport(["error": "command_too_long"]) }
                    continue
                }
                DispatchQueue.main.async { [weak self] in self?.labCommand(line) }
                if line == "close" { return }
            }
            DispatchQueue.main.async { [weak self] in self?.finish() }
        }
    }
    func mouseEvent(_ px: Int, _ py: Int, _ action: Int) {
        // The window is bottom-up. Anchor the fixture to the visible canvas
        // rect in window space, independently of the input implementation.
        let rect = canvas.convert(canvas.bounds, to: nil)
        let pt = NSPoint(
            x: rect.minX + (CGFloat(px) + 0.5) / win.backingScaleFactor,
            y: rect.maxY - (CGFloat(py) + 0.5) / win.backingScaleFactor)
        let type: [NSEvent.EventType] = [.leftMouseDown, .leftMouseDragged, .leftMouseUp]
        guard
            let e = NSEvent.mouseEvent(
                with: type[action], location: pt, modifierFlags: [], timestamp: clockNow(),
                windowNumber: win.windowNumber, context: nil, eventNumber: 1, clickCount: 1,
                pressure: action == 2 ? 0 : 1)
        else { return }
        if action == 0 {
            canvas.mouseDown(with: e)
        } else if action == 1 {
            canvas.mouseDragged(with: e)
        } else {
            canvas.mouseUp(with: e)
        }
    }
    func labCommand(_ text: String) {
        guard lab, !closing, let ptr = session else { return }
        let a = text.split(separator: " ")
        let c = a.first ?? ""
        let p = a.dropFirst().compactMap { Int($0) }
        var out: DataRow = ["ok": true]
        let v = canvas.viewport
        switch c {
        case "status": out = summary()
        case "front":
            win.orderFrontRegardless()
            canvas.restoreVisibility()
        case "hide": win.orderOut(nil)
        case "stage":
            win.level = .floating
            if let rect = win.screen?.visibleFrame {
                win.setFrameTopLeftPoint(NSPoint(x: rect.minX + 8, y: rect.maxY - 8))
            }
            win.orderFrontRegardless()
        case "unstage": win.level = .normal
        case "layout":
            out = [
                "valid": win.contentView?.hasAmbiguousLayout == false && !canvas.hasAmbiguousLayout
                    && !stack.hasAmbiguousLayout, "buttons": stack.arrangedSubviews.count,
                "bar_height": Self.toolbarHeight,
            ]
        case "resize" where p.count == 2 && (320...2048).contains(p[0]) && (270...1600).contains(p[1]):
            win.setContentSize(NSSize(width: p[0], height: p[1] + Self.toolbarHeight))
            win.center()
            win.contentView?.layoutSubtreeIfNeeded()
            canvas.resizeSurface()
            out = summary()
        case "disconnect":
            disconnect()
            out = summary()
        case "reconnect": reconnect()
        case "begin":
            if !canvas.meter.begin(nd_stats(ptr)) { out = ["error": "measurement_busy"] }
        case "end":
            if canvas.meter.end(nd_stats(ptr), reply: { writeReport($0) }) { return }
            out = ["error": "not_measuring"]
        case "project" where p.count == 1 && [1, 2].contains(p[0]):
            if let r = try? canvas.projectedFixture(p[0]) { out = r } else { out = ["error": "target"] }
        case "focus-loss":
            windowDidResignKey(Notification(name: NSWindow.didResignKeyNotification, object: win))
            out = summary()
        case "outside":
            mouseEvent(0, 0, 1)
            out = summary()
        case "fit": fitWindow()
        case "rotate": rotateRight()
        case "volume-up": volumeUp()
        case "volume-down": volumeDown()
        case "snapshot":
            if let data = canvas.snapshot(), let rep = NSBitmapImageRep(data: data) {
                out = ["size": [rep.pixelsWide, rep.pixelsHigh]]
            } else { out = ["error": "snapshot"] }
        case "bar":
            let b = v.box
            if b.x > 0 || b.y > 0 {
                mouseEvent(0, 0, 0)
                mouseEvent(0, 0, 2)
                out = summary()
            } else {
                out = ["error": "no_bar"]
            }
        case "key", "holdkey", "keyup":
            guard let n = p.first, let code = UInt16(exactly: n) else {
                writeReport(["error": "key"])
                return
            }
            let types: [NSEvent.EventType] =
                (c == "key" ? [.keyDown, .keyUp] : (c == "holdkey" ? [.keyDown] : [.keyUp]))
            for t in types {
                if let e = NSEvent.keyEvent(
                    with: t, location: .zero, modifierFlags: [], timestamp: clockNow(),
                    windowNumber: win.windowNumber, context: nil, characters: code == 0 ? "a" : "",
                    charactersIgnoringModifiers: "", isARepeat: false, keyCode: code)
                {
                    if t == .keyDown { canvas.keyDown(with: e) } else { canvas.keyUp(with: e) }
                }
            }
        case "tap", "down", "move", "up", "grid", "griddown", "gridmove", "gridup":
            guard active, p.count >= 2, (0..<v.width).contains(p[0]), (0..<v.height).contains(p[1]) else {
                writeReport(["error": "bounds"])
                return
            }
            var g = v
            if c.hasPrefix("grid") {
                guard p.count == 3, [1, 2].contains(p[2]) else {
                    writeReport(["error": "scale"])
                    return
                }
                let scale = p[2]
                let (w, h) = v.fixtureSize
                g.box = Box.fit(w * scale, h * scale, v.width, v.height)
            }
            let b = g.box
            let x = b.x + (2 * p[0] + 1) * b.w / (2 * g.width)
            let y = b.y + (2 * p[1] + 1) * b.h / (2 * g.height)
            guard let target = g.place(x, y) else {
                writeReport(["error": "projection"])
                return
            }
            let actions: [Int] =
                c.hasSuffix("down") ? [0] : (c.hasSuffix("up") ? [2] : (c.hasSuffix("move") ? [1] : [0, 2]))
            for j in actions {
                if c.hasPrefix("grid") {
                    canvas.sendBacking(x: x, y: y, action: j, transform: g)
                } else {
                    mouseEvent(x, y, j)
                }
            }
            out = [
                "expect": [target.2, target.3], "natural": [target.0, target.1], "backing": [x, y],
                "box": [b.x, b.y, b.w, b.h],
            ]
        case "reset": canvas.releaseAll()
        case "ime-on", "ime-off":
            if (c == "ime-on") != canvas.isEditing { toggleEdit() }
        case "mark":
            if !canvas.isEditing { toggleEdit() }
            canvas.setMarkedText(
                NSAttributedString(string: "zhongwen"), selectedRange: NSRange(location: 8, length: 0),
                replacementRange: NSRange(location: NSNotFound, length: 0))
            out = summary()
            out["candidate_anchor"] =
                canvas.firstRect(forCharacterRange: canvas.markedRange(), actualRange: nil).height > 0
        case "cancel":
            canvas.doCommand(by: #selector(NSResponder.cancelOperation(_:)))
            out = summary()
        case "commit", "ascii":
            canvas.insertText(
                c == "commit" ? "中文测试" : "abc", replacementRange: NSRange(location: NSNotFound, length: 0))
        case "close":
            finish()
            return
        default: out = ["error": "unsupported"]
        }
        writeReport(out)
    }
}
