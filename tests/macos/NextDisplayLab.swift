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
        return checkModifierEvents { key, flags in
            let event = NSEvent.keyEvent(
                with: .flagsChanged, location: .zero, modifierFlags: flags, timestamp: clockNow(),
                windowNumber: win.windowNumber, context: nil, characters: "",
                charactersIgnoringModifiers: "", isARepeat: false, keyCode: key)!
            canvas.flagsChanged(with: event)
            return Set(canvas.keys.keys)
        }
    }

    func runProbe() {
        let modifiers = probeModifiers()
        canvas.probeRejectedFrames()
        canvas.meter.begin(NDStats())
        var n = 0
        _ = Timer.scheduledTimer(withTimeInterval: 1.0 / 50.0, repeats: true) { [self] t in
            n += 1
            if n <= 44 {
                canvas.drawProbe(n)
                return
            }
            t.invalidate()
            canvas.meter.end(NDStats()) { [self] stats in
                writeReport(["probe": summary(), "sample": stats, "modifier_events": modifiers])
                finish()
            }
        }
    }
    func listen() {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            while let line = readLine(), line.utf8.count < 80 {
                DispatchQueue.main.async { [weak self] in self?.labCommand(line) }
                if line == "close" { return }
            }
            DispatchQueue.main.async { [weak self] in self?.win.performClose(nil) }
        }
    }
    func mouseEvent(_ px: Int, _ py: Int, _ action: Int) {
        let p = canvas.convertFromBacking(NSPoint(x: Double(px) + 0.5, y: Double(py) + 0.5))
        let pt = canvas.convert(p, to: nil)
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
        case "begin": canvas.meter.begin(nd_stats(ptr))
        case "end" where canvas.meter.measuring:
            canvas.meter.end(nd_stats(ptr)) { writeReport($0) }
            return
        case "project" where p.count == 1 && [1, 2].contains(p[0]):
            if let r = try? canvas.projectedFixture(p[0]) { out = r } else { out = ["error": "target"] }
        case "focus-loss":
            windowDidResignKey(Notification(name: NSWindow.didResignKeyNotification, object: win))
            out = summary()
        case "outside":
            mouseEvent(0, 0, 1)
            out = summary()
        case "fit": fitWindow()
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
            win.performClose(nil)
            return
        default: out = ["error": "unsupported"]
        }
        writeReport(out)
    }
}
