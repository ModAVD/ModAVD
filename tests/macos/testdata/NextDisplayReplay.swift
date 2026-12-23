import AppKit
import Foundation

// The transport classifier, timeout and projection are shared with the window.
// Until Manager attaches, this harness supplies the controller and its clock.
@main
struct Replay {
    typealias Row = [String: Any]

    static func main() throws {
        let listen = ["--listen", "--rendezvous", "0123456789abcdef"]
        let pinned = listen + ["--peer-manifest", "fedcba9876543210"]
        let serial = ["-psn_0_1234"]
        precondition(listenerArguments(listen)?.manifest == "")
        precondition(listenerArguments(serial + pinned)?.manifest == pinned.last)
        precondition(listenerArguments(pinned + serial)?.key == listen[2])
        for invalid in [serial + pinned + serial, listen + ["-psn_1_x"], listen + ["-psn__1"],
                        listen + ["-psn_0_4294967296"], listen + ["--lab"], listen + serial + Array(pinned.suffix(2))] {
            precondition(listenerArguments(invalid) == nil)
        }
        let data = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
        let spec = try JSONSerialization.jsonObject(with: data) as! Row
        let initial = spec["initial"] as! Row
        let panel = spec["panel"] as! [Int]
        var stream = initial["stream"] as! Int
        var geometry = initial["geometry"] as! Int
        var cw = initial["cw"] as! Int
        var size = initial["size"] as! [Int]
        let active = spec["active"] as! [String: String]
        var owner = active["window_session_id"]
        var contacts = Set<Int>()
        var last = -1
        var now = 0
        var timeouts = 0
        var waiting = FrameWait()
        let events = spec["events"] as! [Row]
        for (index, e) in events.enumerated() {
            let op = e["op"] as! String
            let message = "event \(index + 1) (\(op))"
            var result = ""
            var released = [Int]()
            if let session = e["session"] as? String, session != owner {
                result = "stale_session"
            } else {
                switch op {
                case "frame":
                    let seq = e["seq"] as! Int
                    let dim = (e["size"] as? [Int]) ?? size
                    let bytes = (e["bytes"] as? Int) ?? dim[0] * dim[1] * 4
                    let format = (e["format"] ?? initial["format"]) as! String
                    let decision = nd_decide(
                        UInt64(e["stream"] as! Int), UInt64(stream), Int64(last), UInt32(seq),
                        format == "RGBA8888" ? 1 : 0, UInt32(dim[0]), UInt32(dim[1]), UInt64(bytes))
                    switch decision {
                    case ND_ACCEPT:
                        let angle = (e["cw"] as? Int) ?? cw
                        result = "accept"
                        if angle != cw || size != dim {
                            released = contacts.sorted()
                            contacts.removeAll()
                            geometry += 1
                            cw = angle
                            size = dim
                            result = "reproject"
                        }
                        last = seq
                        waiting.cancel()
                    case ND_INACTIVE:
                        waiting.cancel()
                        released = contacts.sorted()
                        contacts.removeAll()
                        result = "inactive"
                    case ND_INVALID: result = "invalid_frame"
                    case ND_DUPLICATE: result = "drop_duplicate"
                    case ND_OLD: result = "drop_old"
                    case ND_STALE: result = "drop_stream"
                    default: fatalError(message)
                    }
                case "open_stream":
                    stream += 1
                    precondition(e["stream"] as? Int == stream, message)
                    last = -1
                    waiting.cancel()
                    if e["display_active"] as? Bool == true {
                        waiting.start(
                            now: Double(now) / 1000, milliseconds: spec["first_frame_timeout_ms"] as! Int)
                    }
                    result = "reset_seq"
                case "advance_ms":
                    now += e["ms"] as! Int
                    if waiting.timedOut(now: Double(now) / 1000) {
                        timeouts += 1
                        precondition(!waiting.timedOut(now: Double(now + 1) / 1000), message)
                        result = "frame_timeout"
                    } else {
                        result = "waiting"
                    }
                case "down":
                    let point = e["at"] as! [Int]
                    let rotated = cw % 180 != 0
                    let g = Projection(
                        width: size[0], height: size[1], rot: [0, 3, 2, 1][cw / 90],
                        box: Box(w: size[0], h: size[1]), panelWidth: panel[rotated ? 1 : 0],
                        panelHeight: panel[rotated ? 0 : 1])
                    let p = g.place(point[0], point[1])!
                    precondition([p.0, p.1] == e["expect"] as! [Int] && owner != nil, message)
                    precondition(contacts.insert(e["id"] as! Int).inserted, message)
                    continue
                case "up":
                    precondition(e["pressure"] as? Int == 0, message)
                    precondition(contacts.remove(e["id"] as! Int) != nil, message)
                    result = "released"
                case "client_eof": result = owner == nil ? "disabled" : "input_enabled"
                case "boot_changed":
                    precondition(e["boot_id"] as? String != active["boot_id"], message)
                    owner = nil
                    contacts.removeAll()
                    result = "revoke_input"
                default: fatalError(message)
                }
            }
            precondition(result == e["expect"] as? String, "\(message): \(result)")
            precondition(released == ((e["release"] as? [Int]) ?? []), message)
            if let expected = e["geometry"] as? Int { precondition(geometry == expected, message) }
        }
        let expected = spec["expected"] as! Row
        precondition(expected["input_owner"] is NSNull && owner == nil)
        precondition(contacts.sorted() == expected["contacts"] as! [Int])
        precondition(stream == expected["stream"] as! Int && last == expected["last_accepted_seq"] as! Int)
        precondition(timeouts == expected["timeouts"] as! Int)
        precondition(nd_decide(7, 7, -1, 73, 1, 1080, 2400, 10_368_000) == ND_ACCEPT)
        precondition(nd_decide(7, 7, -1, 74, 1, 2400, 2400, 23_040_000) == ND_INVALID)
        precondition(nd_decide(7, 7, 0, 1, 1, 864, 1920, 6_635_520) == ND_ACCEPT)
        precondition(nd_matches_panel(864, 1920, 1080, 2400) != 0)
        precondition(nd_matches_panel(864, 1919, 1080, 2400) != 0)
        precondition(nd_matches_panel(1919, 864, 2400, 1080) != 0)
        precondition(nd_matches_panel(865, 1920, 1080, 2400) == 0)
        precondition(nd_matches_panel(720, 1280, 1080, 2400) == 0)
        precondition(nd_matches_panel(864, 1920, 0, 0) == 0)
        precondition(nd_matches_panel(UInt32.max, 1, 1, UInt32.max) == 0)
        let tall = Projection(
            width: 864, height: 1920, box: Box(w: 864, h: 1920),
            panelWidth: 1080, panelHeight: 2400)
        let far = tall.place(863, 1919)!
        precondition(far.0 == 1079 && far.1 == 2399)
        var held = Set<UInt16>()
        let count = checkModifierEvents { key, flags in
            if modifierDown(key, flags, held: held.contains(key))! {
                held.insert(key)
            } else {
                held.remove(key)
            }
            return held
        }
        print(events.count, timeouts, count)
    }
}
