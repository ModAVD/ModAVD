import AppKit
import Darwin
import Foundation
import QuartzCore

private func notify(_ context: UnsafeMutableRawPointer?) {
    guard let context = context else { return }
    Unmanaged<DisplayApp>.fromOpaque(context).takeUnretainedValue().wake.add(data: 1)
}
// Lifetime is owned by DisplayApp. The two queues drain in order before
// nd_close, and no new tasks are admitted after closing is set on main.
private struct SessionHandle: @unchecked Sendable {
    let raw: UnsafeMutableRawPointer
    init(_ raw: UnsafeMutableRawPointer) { self.raw = raw }
}

@main
final class DisplayApp: NSObject, NSApplicationDelegate, NSWindowDelegate {
    static func main() {
        signal(SIGPIPE, SIG_IGN)
        umask(0o077)
        let app = NSApplication.shared
        let delegate = DisplayApp()
        app.delegate = delegate
        app.setActivationPolicy(delegate.testing ? .accessory : .regular)
        withExtendedLifetime(delegate) { app.run() }
    }
    #if ND_TESTING
        let lab = CommandLine.arguments.contains("--lab")
        let probe = CommandLine.arguments.contains("--probe")
    #else
        let lab = false, probe = false
    #endif
    let listening = CommandLine.arguments.contains("--listen")
    private var listener: UnsafeMutableRawPointer?
    let connectedMode = CommandLine.arguments.contains("--attach")
    let supervised = CommandLine.arguments.contains("--supervised")
    var testing: Bool { lab || probe }
    static let toolbarHeight = 40
    static let minimumCanvas = CGSize(width: 345, height: 291)
    var win: NSWindow!
    let canvas = MetalCanvas()
    let label = NSTextField(labelWithString: "")
    let info = NSTextField(labelWithString: "")
    let hint = NSTextField(labelWithString: "")
    let placeholder = NSTextField(labelWithString: "")
    let dot = NSView()
    let imeButton = NSButton()
    let stack = NSStackView()
    let input = DispatchQueue(label: "org.modavd.NextDisplay.input", qos: .userInteractive)
    let control = DispatchQueue(label: "org.modavd.NextDisplay.control", qos: .userInitiated)
    let wake = DispatchSource.makeUserDataAddSource(queue: .main)
    var timer: Timer?
    var session: UnsafeMutableRawPointer?
    var active = false
    var closing = false
    var changing = false
    #if ND_TESTING
        var errorCode = 0, events = 0, failures = 0, commitResult = -1
        var angleRefreshes = 0
        var probeTimer: Timer?
    #endif
    var placedInitialWindow = false
    var opening = false, terminated = false, awaitingReply = false
    var frameWait = FrameWait()
    var lastRx = 0.0
    var loops = 0
    var checkingAngle = false
    var requestedAt = 0.0, firstAfterConnect = 0.0
    var firstConnect = true
    func applicationDidFinishLaunching(_ note: Notification) {
        wake.setEventHandler { [weak self] in self?.onFrame() }
        wake.activate()
        do {
            #if ND_TESTING
                if probe && CommandLine.arguments.contains("--fail-setup") { throw PreviewError.unavailable }
            #endif
            try canvas.start()
        } catch {
            writeReport(["error": "metal_setup", "kind": (error as NSError).code])
            NSApp.terminate(nil)
            return
        }
        canvas.owner = self
        canvas.cursorHint = { [weak self] text in
            self?.hint.stringValue = text
            self?.hint.isHidden = text.isEmpty
        }
        canvas.standby = { [weak self] on in self?.placeholder.isHidden = !on }
        setupWindow()
        if listening {
            let args = Array(CommandLine.arguments.dropFirst())
            guard (args.count == 3 || (args.count == 5 && args[3] == "--peer-manifest" && !args[4].isEmpty)),
                args[0] == "--listen", args[1] == "--rendezvous"
            else {
                finish()
                return
            }
            var error: UnsafePointer<CChar>?
            let ptr = Unmanaged.passUnretained(self).toOpaque()
            listener = nd_listen(args[2], args.count == 5 ? args[4] : "", notify, ptr, &error)
            guard listener != nil else {
                writeReport(["error": error.map { String(cString: $0) } ?? "listen_failed"])
                finish()
                return
            }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 0.18, repeats: true) { [weak self] _ in self?.tick() }
        #if ND_TESTING
            if probe {
                runProbe()
                return
            }
        #endif
        if listening { return }
        if !lab && !connectedMode {
            placeholder.stringValue = "请通过本地测试启动器连接模拟器"
            showStatus("尚未连接")
            return
        }
        let ptr = Unmanaged.passUnretained(self).toOpaque()
        guard let s = nd_open(0, notify, ptr) else {
            writeReport(["error": "invalid_local_handoff"])
            finish()
            return
        }
        session = s
        reconnect()
        #if ND_TESTING
            if lab {
                listen()
                return
            }
        #endif
        if supervised && connectedMode {
            // Only the private launcher holds the write end. EOF requests normal window closure.
            DispatchQueue.global(qos: .utility).async { [weak self] in
                var byte: UInt8 = 0
                while true {
                    let count = Darwin.read(0, &byte, 1)
                    if count == 0 { break }
                    if count < 0 && errno != EINTR { return }
                }
                DispatchQueue.main.async { [weak self] in self?.finish() }
            }
        }
    }
    func setupWindow() {
        let bounds = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let mw = min(1040, Int(bounds.width) - 48)
        let mh = min(630, Int(bounds.height) - 110)
        let size = CGSize(width: mw, height: mh)
        win = NSWindow(
            contentRect: NSRect(origin: .zero, size: size),
            styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        win.title = "NextDisplay"
        win.isReleasedWhenClosed = false
        win.delegate = self
        win.isRestorable = false
        win.contentMinSize = CGSize(
            width: Self.minimumCanvas.width, height: Self.minimumCanvas.height + CGFloat(Self.toolbarHeight))
        win.appearance = NSAppearance(named: .darkAqua)
        win.backgroundColor = NSColor(srgbRed: 0.065, green: 0.08, blue: 0.098, alpha: 1)
        win.collectionBehavior = [.fullScreenPrimary]
        let root = NSView(frame: NSRect(origin: .zero, size: size))
        win.contentView = root
        let bar = NSView()
        bar.wantsLayer = true
        bar.layer?.backgroundColor = NSColor(srgbRed: 0.095, green: 0.116, blue: 0.14, alpha: 1).cgColor
        for v in [canvas as NSView, bar, placeholder, hint] {
            root.addSubview(v)
            v.translatesAutoresizingMaskIntoConstraints = false
        }
        placeholder.stringValue = "等待已验证的本地模拟器"
        placeholder.font = .systemFont(ofSize: 15, weight: .medium)
        placeholder.textColor = .secondaryLabelColor
        hint.isHidden = true
        hint.font = .systemFont(ofSize: 18, weight: .medium)
        hint.textColor = .white
        hint.drawsBackground = true
        hint.backgroundColor = NSColor.black.withAlphaComponent(0.82)
        hint.alignment = .center
        dot.wantsLayer = true
        dot.layer?.cornerRadius = 4
        for v in [dot, label, info, stack] as [NSView] {
            bar.addSubview(v)
            v.translatesAutoresizingMaskIntoConstraints = false
        }
        label.font = .systemFont(ofSize: 12, weight: .semibold)
        label.textColor = .white
        label.lineBreakMode = .byTruncatingTail
        info.font = .monospacedDigitSystemFont(ofSize: 11, weight: .medium)
        info.textColor = .secondaryLabelColor
        info.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        info.lineBreakMode = .byTruncatingTail
        info.maximumNumberOfLines = 1
        stack.orientation = .horizontal
        stack.spacing = 6
        for (name, description, action) in [
            ("chevron.backward", "返回", #selector(goBack)), ("house", "主屏幕", #selector(home)),
            ("character.cursor.ibeam", "切换输入法模式  ⌘I", #selector(toggleEdit)),
            ("arrow.clockwise", "重新连接  ⌘R", #selector(reconnect)),
        ] {
            let button = action == #selector(toggleEdit) ? imeButton : NSButton()
            button.title = ""
            button.isBordered = false
            button.imagePosition = .imageOnly
            button.image =
                NSImage(systemSymbolName: name, accessibilityDescription: description)
                ?? NSImage(systemSymbolName: "keyboard", accessibilityDescription: description)
            button.toolTip = description
            button.target = self
            button.action = action
            button.refusesFirstResponder = true
            button.widthAnchor.constraint(equalToConstant: 29).isActive = true
            button.heightAnchor.constraint(equalToConstant: 26).isActive = true
            button.contentTintColor = .labelColor
            stack.addArrangedSubview(button)
        }
        NSLayoutConstraint.activate([
            canvas.topAnchor.constraint(equalTo: root.topAnchor),
            canvas.leadingAnchor.constraint(equalTo: root.leadingAnchor),
            canvas.trailingAnchor.constraint(equalTo: root.trailingAnchor),
            canvas.bottomAnchor.constraint(equalTo: bar.topAnchor),
            bar.bottomAnchor.constraint(equalTo: root.bottomAnchor),
            bar.leadingAnchor.constraint(equalTo: root.leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: root.trailingAnchor),
            bar.heightAnchor.constraint(equalToConstant: CGFloat(Self.toolbarHeight)),
            placeholder.centerXAnchor.constraint(equalTo: canvas.centerXAnchor),
            placeholder.centerYAnchor.constraint(equalTo: canvas.centerYAnchor),
            hint.centerXAnchor.constraint(equalTo: canvas.centerXAnchor),
            hint.bottomAnchor.constraint(equalTo: canvas.bottomAnchor, constant: -24),
            hint.widthAnchor.constraint(lessThanOrEqualTo: canvas.widthAnchor, constant: -20),
            hint.heightAnchor.constraint(equalToConstant: 31),
            dot.centerYAnchor.constraint(equalTo: bar.centerYAnchor),
            dot.leadingAnchor.constraint(equalTo: bar.leadingAnchor, constant: 15),
            dot.widthAnchor.constraint(equalToConstant: 8), dot.heightAnchor.constraint(equalToConstant: 8),
            label.centerYAnchor.constraint(equalTo: bar.centerYAnchor),
            label.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 8),
            info.leadingAnchor.constraint(equalTo: label.trailingAnchor, constant: 12),
            info.centerYAnchor.constraint(equalTo: bar.centerYAnchor),
            info.trailingAnchor.constraint(lessThanOrEqualTo: stack.leadingAnchor, constant: -4),
            stack.trailingAnchor.constraint(equalTo: bar.trailingAnchor, constant: -12),
            stack.centerYAnchor.constraint(equalTo: bar.centerYAnchor),
        ])
        buildMenu()
        win.center()
        win.makeFirstResponder(canvas)
        showStatus("正在连接")
        if listening {
            win.orderOut(nil)
        } else if testing {
            win.orderFrontRegardless()
        } else {
            win.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
        win.contentView?.layoutSubtreeIfNeeded()
        canvas.resizeSurface()
    }
    func buildMenu() {
        let root = NSMenu()
        let first = NSMenuItem()
        root.addItem(first)
        let appMenu = NSMenu(title: "NextDisplay")
        first.submenu = appMenu
        appMenu.addItem(
            withTitle: "隐藏 NextDisplay", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(
            withTitle: "退出 NextDisplay", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let cmd = NSMenuItem()
        root.addItem(cmd)
        let actions = NSMenu(title: "模拟器")
        cmd.submenu = actions
        for (name, selector, key) in [
            ("切换文字输入", #selector(toggleEdit), "i"), ("重新连接", #selector(reconnect), "r"),
            ("返回", #selector(goBack), "["), ("主屏幕", #selector(home), "1"),
        ] {
            let item = actions.addItem(withTitle: name, action: selector, keyEquivalent: key)
            item.target = self
        }
        let wnd = NSMenuItem()
        root.addItem(wnd)
        let options = NSMenu(title: "窗口")
        wnd.submenu = options
        options.addItem(withTitle: "适应画面", action: #selector(fitWindow), keyEquivalent: "0").target = self
        options.addItem(
            withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        options.addItem(withTitle: "关闭", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.mainMenu = root
        NSApp.windowsMenu = options
    }
    @objc func fitWindow() {
        let v = canvas.viewport
        guard canvas.live, !win.styleMask.contains(.fullScreen), let area = win.screen?.visibleFrame else {
            return
        }
        let scale = min((area.width - 96) / Double(v.width), (area.height - 128) / Double(v.height), 1.0)
        guard scale > 0 else { return }
        let width = max(Int(Self.minimumCanvas.width), Int((Double(v.width) * scale).rounded()))
        let height = max(Int(Self.minimumCanvas.height), Int((Double(v.height) * scale).rounded()))
        let old = win.frame
        win.setContentSize(NSSize(width: width, height: height + Self.toolbarHeight))
        let f = win.frame
        let x = max(area.minX, min(area.maxX - f.width, old.midX - f.width / 2))
        let y = max(area.minY, min(area.maxY - f.height, old.midY - f.height / 2))
        win.setFrameOrigin(.init(x: x.rounded(), y: y.rounded()))
    }
    func showStatus(_ value: String) {
        label.stringValue = value
        dot.layer?.backgroundColor = (active ? NSColor.systemMint : NSColor.systemOrange).cgColor
    }
    func tick() {
        if closing { return }
        loops += 1
        #if ND_TESTING
            canvas.meter.sample()
        #endif
        canvas.restoreVisibility()
        if changing && !active && frameWait.timedOut(now: clockNow()) {
            showStatus("等待画面")
            if lab || (supervised && firstConnect) { writeReport(["frame_timeout": true]) }
        }
        guard loops % 3 == 0 else { return }
        if canvas.live {
            let v = canvas.viewport
            #if ND_TESTING
                let fps = canvas.meter.summary()["current_fps"] as? Int ?? 0
                info.stringValue = "\(v.width) × \(v.height)   ·   " + (fps == 0 ? "静止" : "\(fps) fps")
            #else
                info.stringValue = "\(v.width) × \(v.height)"
            #endif
        } else {
            info.stringValue = "AppKit  ·  Metal"
        }
    }
    func onFrame() {
        guard !closing else { return }
        var granted = !listening
        if let listener {
            let event = nd_listener_event(listener)
            if event.closing != 0 {
                if event.paused != 0 { showStatus("客体身份已失效，输入已暂停") }
                finish()
                return
            }
            if session == nil, let client = event.client {
                session = client
                reconnect()
                return
            }
            granted = event.granted != 0
            if event.hide != 0 {
                canvas.releaseAll()
                win.orderOut(nil)
            }
            if event.reveal != 0 && granted {
                if win.isMiniaturized { win.deminiaturize(nil) }
                win.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
                canvas.restoreVisibility()
            }
        }
        guard !opening, let s = session else { return }
        let st = nd_stats(s)
        if st.state == 4 {
            active = false
            changing = false
            canvas.reset()
            showStatus("连接已中断")
            if let listener {
                nd_listener_frame(listener, 0)
                finish()
            }
            return
        }
        if !changing && !active { return }
        canvas.receive(s)
        if canvas.live && canvas.viewport.epoch == st.epoch && st.state == 2 {
            frameWait.cancel()
            if let listener { nd_listener_frame(listener, 1) }
            guard granted else {
                showStatus("等待授权")
                return
            }
            active = true
            lastRx = clockNow()
            if st.hint == 1 { confirmOrientation(st.epoch, st.geometry) }
            if changing {
                changing = false
                firstAfterConnect = 1000 * (lastRx - requestedAt)
                showStatus(canvas.isEditing ? "文字输入" : "已连接")
                if !placedInitialWindow && !testing {
                    placedInitialWindow = true
                    fitWindow()
                }
                if firstConnect && (lab || supervised) {
                    firstConnect = false
                    writeReport([
                        "ready": true, "epoch": st.epoch, "booted": st.booted, "auth_denied": st.auth_refused,
                        "seq": canvas.viewport.seq, "elapsed_ms": round3(firstAfterConnect),
                    ])
                }
            }
        } else if st.state == 3 {
            if let listener { nd_listener_frame(listener, 1) }
            active = false
            frameWait.cancel()
            showStatus("屏幕不活动")
            changing = true
            requestedAt = clockNow()
        }
    }
    func confirmOrientation(_ epoch: UInt64, _ geometry: UInt64) {
        guard !checkingAngle else { return }
        checkingAngle = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.06) { [weak self] in
            guard let own = self else { return }
            guard !own.closing, own.active, let ptr = own.session else {
                own.checkingAngle = false
                return
            }
            let handle = SessionHandle(ptr)
            own.control.async { [weak own] in
                let verified =
                    nd_verify_orientation(handle.raw, epoch, geometry) == 1
                DispatchQueue.main.async { [weak own] in
                    guard let a = own else { return }
                    a.checkingAngle = false
                    guard verified, !a.closing, a.active, !a.changing, let ref = a.session else { return }
                    let st = nd_stats(ref)
                    guard st.state == 2, st.epoch == epoch, st.geometry == geometry else { return }
                    #if ND_TESTING
                        a.angleRefreshes += 1
                    #endif
                    a.reconnect()
                }
            }
        }
    }
    // Main enqueues lifecycle barriers only after disabling input. The fast
    // queue first drains releases, then the control queue drains long RPCs.
    private func afterInput<T: Sendable>(
        _ operation: @escaping @Sendable () -> T,
        then completion: @escaping @MainActor @Sendable (T) -> Void
    ) {
        input.async { [control] in
            control.async {
                let result = operation()
                DispatchQueue.main.async { completion(result) }
            }
        }
    }
    @objc func reconnect() {
        guard let ptr = session, !closing, !opening else { return }
        canvas.releaseAll()
        if let listener { nd_listener_frame(listener, 0) }
        active = false
        canvas.reset()
        changing = true
        requestedAt = clockNow()
        showStatus("正在连接")
        frameWait.cancel()
        opening = true
        let handle = SessionHandle(ptr)
        afterInput {
            nd_start(handle.raw)
        } then: { [weak self] code in
            guard let owner = self, !owner.closing else { return }
            owner.opening = false
            if code != 0 {
                owner.changing = false
                owner.showStatus("认证或连接失败")
                if owner.listening { owner.finish() }
                if owner.lab || (owner.supervised && owner.firstConnect) {
                    writeReport(["connect_error": code])
                }
            } else {
                owner.frameWait.start(now: clockNow())
                owner.onFrame()
            }
        }
    }
    #if ND_TESTING
        func disconnect() {
            guard let ptr = session, !closing else { return }
            canvas.releaseAll()
            active = false
            changing = false
            let handle = SessionHandle(ptr)
            afterInput {
                nd_stop(handle.raw)
            } then: { _ in
            }
            canvas.reset()
            showStatus("已断开")
        }
    #endif
    func ordered(_ epoch: UInt64, _ task: @escaping (UnsafeMutableRawPointer) -> Int32, _ text: Bool = false) {
        guard !closing, let ptr = session else { return }
        let handle = SessionHandle(ptr)
        (text ? control : input).async { [weak self] in
            let rc = task(handle.raw)
            DispatchQueue.main.async { [weak self] in
                self?.inputCompleted(rc, text: text, epoch: epoch)
            }
        }
    }
    func inputCompleted(_ rc: Int32, text: Bool, epoch: UInt64) {
        guard !closing, active, canvas.viewport.epoch == epoch else { return }
        #if ND_TESTING
            if text { commitResult = Int(rc) }
            events += 1
            if rc != 0 {
                errorCode = Int(rc)
                failures += 1
            }
        #endif
        if rc != 0 {
            // Keep the session usable for releases.
            dot.layer?.backgroundColor = NSColor.systemOrange.cgColor
            label.stringValue = text ? "文字未提交" : "输入暂停"
        }
    }
    func sendTouch(_ x: Int, _ y: Int, _ pressure: Int, _ g: Projection) {
        ordered(g.epoch, { nd_touch($0, Int32(x), Int32(y), Int32(pressure), g.epoch, g.geometry) })
    }
    func sendKey(_ code: Int, _ down: Bool, _ epoch: UInt64) {
        ordered(epoch, { nd_key($0, Int32(code), down ? 1 : 0, epoch) })
    }
    func commitText(_ text: String, _ epoch: UInt64) {
        #if ND_TESTING
            commitResult = -1
        #endif
        ordered(epoch, { ptr in text.withCString { nd_commit(ptr, $0, epoch) } }, true)
    }
    func tapKey(_ key: Int) {
        guard active else { return }
        sendKey(key, true, canvas.viewport.epoch)
        sendKey(key, false, canvas.viewport.epoch)
    }
    @objc func goBack() { tapKey(158) }
    @objc func home() { tapKey(102) }
    @objc func toggleEdit() {
        canvas.releaseAll()
        canvas.isEditing.toggle()
        imeButton.contentTintColor = canvas.isEditing ? .systemMint : .labelColor
        if active { showStatus(canvas.isEditing ? "文字输入" : "已连接") }
        win.makeFirstResponder(canvas)
    }
    func windowDidChangeOcclusionState(_ notification: Notification) {
        guard !closing, let window = win, window.occlusionState.contains(.visible) else { return }
        canvas.restoreVisibility()
    }
    func windowDidResignKey(_ notification: Notification) { canvas.releaseAll() }
    func windowWillMiniaturize(_ notification: Notification) { canvas.releaseAll() }
    func windowDidDeminiaturize(_ notification: Notification) {
        canvas.resizeSurface()
        canvas.redisplay()
    }
    func windowWillClose(_ notification: Notification) { finish() }
    // An accessory window may temporarily leave the window list while hidden.
    // End the session on explicit close, termination or supervised EOF.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if terminated { return .terminateNow }
        awaitingReply = true
        finish()
        return .terminateLater
    }
    func finish() {
        guard !closing else { return }
        if let listener { nd_listener_stopping(listener) }
        canvas.releaseAll()
        closing = true
        active = false
        timer?.invalidate()
        #if ND_TESTING
            probeTimer?.invalidate()
            probeTimer = nil
        #endif
        wake.cancel()
        win?.orderOut(nil)
        let handle = session.map(SessionHandle.init)
        let server = listener.map(SessionHandle.init)
        session = nil
        listener = nil
        afterInput {
            if let server {
                nd_listener_close(server.raw)
            } else if let handle {
                nd_close(handle.raw)
            }
        } then: { [self] _ in
            terminated = true
            if lab || supervised {
                var result: DataRow = ["closed": true, "clean": true]
                #if ND_TESTING
                    result["presented"] = canvas.meter.summary()["presented"] ?? 0
                    result["brew"] = nd_resources().brew
                #endif
                writeReport(result)
            }
            if awaitingReply { NSApp.reply(toApplicationShouldTerminate: true) } else { NSApp.terminate(nil) }
        }
    }
}
