import AppKit
import Foundation
import Metal
import QuartzCore

enum PreviewError: Error { case unavailable, readback }
final class MetalCanvas: NSView {
    weak var owner: DisplayApp?
    #if ND_TESTING
        var meter = Meter()
    #endif
    var viewport = Projection()
    var live = false, isEditing = false
    var marked = NSMutableAttributedString(string: "")
    var selection = NSRange(location: NSNotFound, length: 0)
    var caretPos = NSPoint.zero
    var touchPoint: (Int, Int)?
    let presentations = Presentations()
    var gestureState: TouchGesture?
    var gestureEnd: DispatchWorkItem?
    var mappingNext = false
    var keyTargets = [UInt16: KeyTarget]()
    var heldContacts = [UInt16: NDContact]()
    let keyHints = KeyHints()
    var keys = [UInt16: Int]()
    #if ND_TESTING
        var imeCommits = 0, imeCancel = 0, preedits = 0
    #endif
    #if ND_TESTING
        var ignored = 0, pointEvents = 0
    #endif
    var activeSize = CGSize.zero
    var scaling = 1.0
    let surface = CAMetalLayer()
    var gpu: MTLDevice!
    var queue: MTLCommandQueue!
    var pipeline: MTLRenderPipelineState!
    private var pool = [MTLTexture?](repeating: nil, count: 3)
    private var fences = [
        DispatchSemaphore(value: 1), DispatchSemaphore(value: 1), DispatchSemaphore(value: 1),
    ]
    private var front = -1
    private var redraw = false, pendingVisible = false
    #if ND_TESTING
        var occluded = 0, retries = 0
    #endif
    private var retryBudget = 0
    var visibleForPresentation: Bool {
        guard let host = window else { return false }
        return host.isVisible && !host.isMiniaturized && host.occlusionState.contains(.visible)
    }
    #if ND_TESTING
        var lastStamp: Int32 = -1
        private var failAllocation = false, failDrawable = false
    #endif
    var standby: ((Bool) -> Void)?
    var cursorHint: ((String) -> Void)?
    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func makeBackingLayer() -> CALayer { surface }
    func start() throws {
        guard let device = MTLCreateSystemDefaultDevice(), let commands = device.makeCommandQueue() else {
            throw PreviewError.unavailable
        }
        gpu = device
        queue = commands
        surface.device = device
        surface.pixelFormat = .bgra8Unorm
        surface.colorspace = CGColorSpace(name: CGColorSpace.sRGB)
        surface.framebufferOnly = true
        surface.isOpaque = true
        surface.maximumDrawableCount = 3
        surface.displaySyncEnabled = true
        surface.presentsWithTransaction = false
        surface.allowsNextDrawableTimeout = true
        surface.backgroundColor = CGColor(gray: 0.025, alpha: 1)
        wantsLayer = true
        let msl = """
            #include <metal_stdlib>
            using namespace metal;
            struct Screen { float4 pos [[position]]; float2 uv; };
            vertex Screen triangle(uint v [[vertex_id]]) {
              float2 p = float2((v<<1u)&2u, v&2u);
              return Screen{float4(p.x*2.0-1.0,1.0-p.y*2.0,0.0,1.0),p};
            }
            fragment float4 rgba(Screen p [[stage_in]], texture2d<float> source [[texture(0)]]) {
              constexpr sampler q(coord::normalized, address::clamp_to_edge, filter::linear);
              return float4(source.sample(q,p.uv).rgb,1.0);
            }
            """
        let lib = try device.makeLibrary(source: msl, options: nil)
        let cfg = MTLRenderPipelineDescriptor()
        cfg.vertexFunction = lib.makeFunction(name: "triangle")
        cfg.fragmentFunction = lib.makeFunction(name: "rgba")
        cfg.colorAttachments[0].pixelFormat = .bgra8Unorm
        pipeline = try device.makeRenderPipelineState(descriptor: cfg)
        resizeSurface()
    }
    override func layout() {
        super.layout()
        resizeSurface()
    }
    override func viewDidChangeBackingProperties() {
        super.viewDidChangeBackingProperties()
        resizeSurface()
    }
    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        resizeSurface()
    }
    func resizeSurface() {
        guard gpu != nil, bounds.width > 0, bounds.height > 0 else { return }
        let b = convertToBacking(bounds)
        let width = max(1, Int(b.width.rounded()))
        let height = max(1, Int(b.height.rounded()))
        let size = CGSize(width: width, height: height)
        let scale = window?.backingScaleFactor ?? 1
        if size == activeSize && scale == scaling { return }
        releaseTouch()
        endGesture()
        releaseMappings()
        activeSize = size
        scaling = scale
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        surface.contentsScale = scale
        surface.drawableSize = size
        CATransaction.commit()
        position()
        if !redraw {
            redraw = true
            DispatchQueue.main.async { [weak self] in
                guard let s = self else { return }
                s.redraw = false
                s.redisplay()
            }
        }
    }
    func position() {
        viewport.box = Box.fit(Int(activeSize.width), Int(activeSize.height), viewport.width, viewport.height)
        updateKeyHints()
    }
    // Snapshot the original oriented RGBA texture, never the macOS screen,
    // text composition, key hints, toolbar, or letterboxing.
    func snapshot() -> Data? {
        guard live, front >= 0, let tex = pool[front],
              fences[front].wait(timeout: .now() + .milliseconds(40)) == .success else { return nil }
        defer { fences[front].signal() }
        let w = tex.width, h = tex.height
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h,
                                         bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                         isPlanar: false, colorSpaceName: .deviceRGB,
                                         bitmapFormat: .alphaNonpremultiplied, bytesPerRow: 4 * w,
                                         bitsPerPixel: 32), let buffer = rep.bitmapData else { return nil }
        tex.getBytes(buffer, bytesPerRow: 4 * w, from: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0)
        return rep.representation(using: .png, properties: [:])
    }
    func reset() {
        releaseAll()
        let old = live
        pendingVisible = false
        live = false
        front = -1
        pool = [nil, nil, nil]
        viewport = Projection()
        updateKeyHints()
        standby?(true)
        if old && visibleForPresentation, let cmd = queue.makeCommandBuffer(),
            let dst = surface.nextDrawable()
        {
            let pass = MTLRenderPassDescriptor()
            let color = pass.colorAttachments[0]!
            color.texture = dst.texture
            color.loadAction = .clear
            color.storeAction = .store
            color.clearColor = MTLClearColor(red: 0.01, green: 0.016, blue: 0.022, alpha: 1)
            if let enc = cmd.makeRenderCommandEncoder(descriptor: pass) {
                enc.endEncoding()
                cmd.present(dst)
                cmd.commit()
            }
        }
    }
    private func texture(_ w: Int, _ h: Int, _ format: MTLPixelFormat, _ usage: MTLTextureUsage)
        -> MTLTexture?
    {
        #if ND_TESTING
            if failAllocation { return nil }
        #endif
        let desc = MTLTextureDescriptor.texture2DDescriptor(
            pixelFormat: format, width: w, height: h, mipmapped: false)
        desc.storageMode = .shared
        desc.usage = usage
        return gpu.makeTexture(descriptor: desc)
    }
    private func encode(_ commands: MTLCommandBuffer, _ tex: MTLTexture, _ dst: MTLTexture, _ box: Box)
        -> Bool
    {
        guard box.w > 0, box.h > 0, box.x + box.w <= dst.width, box.y + box.h <= dst.height else {
            return false
        }
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = dst
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .store
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0.0, green: 0.0, blue: 0.0, alpha: 1)
        guard let e = commands.makeRenderCommandEncoder(descriptor: pass) else { return false }
        e.setViewport(
            MTLViewport(
                originX: Double(box.x), originY: Double(box.y), width: Double(box.w), height: Double(box.h),
                znear: 0, zfar: 1))
        e.setRenderPipelineState(pipeline)
        e.setFragmentTexture(tex, index: 0)
        e.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        e.endEncoding()
        return true
    }
    // restoreVisibility runs on the existing timer. A single static frame
    // can recover from a missing drawable without polling on the main queue.
    private func retryPresentation(_ slot: Int, _ epoch: UInt64, _ seq: UInt32) {
        guard live, front == slot, viewport.epoch == epoch, viewport.seq == seq,
            retryBudget > 0, !pendingVisible
        else { return }
        retryBudget -= 1
        pendingVisible = true
        #if ND_TESTING
            retries += 1
        #endif
    }
    private func nextDrawable() -> CAMetalDrawable? {
        #if ND_TESTING
            if failDrawable { return nil }
        #endif
        return surface.nextDrawable()
    }
    private func draw(_ slot: Int, new: Bool) {
        let fence = fences[slot]
        guard let tex = pool[slot], let cmd = queue.makeCommandBuffer(), let out = nextDrawable()
        else {
            fence.signal()
            retryPresentation(slot, viewport.epoch, viewport.seq)
            #if ND_TESTING
                meter.busy()
            #endif
            return
        }
        let b = Box.fit(out.texture.width, out.texture.height, tex.width, tex.height)
        guard encode(cmd, tex, out.texture, b) else {
            fence.signal()
            return
        }
        let seq = viewport.seq
        let epoch = viewport.epoch
        #if ND_TESTING
            let stamp = lastStamp
            let record = meter
        #endif
        if new {
            let counter = presentations
            out.addPresentedHandler { [weak self] drawable in
                let t = drawable.presentedTime
                counter.record(t, epoch: epoch)
                #if ND_TESTING
                    record.didPresent(t, seq, stamp, epoch)
                #endif
                // A transition out of occlusion can retire the first drawable
                // without a presentation. Keep only the newest static frame.
                if !t.isFinite || t <= 0 {
                    DispatchQueue.main.async { [weak self] in
                        self?.retryPresentation(slot, epoch, seq)
                    }
                }
            }
            #if ND_TESTING
                record.submit()
            #endif
        }
        cmd.addCompletedHandler { done in
            #if ND_TESTING
                if done.status == .error { record.failure() }
            #endif
            fence.signal()
        }
        cmd.present(out)
        cmd.commit()
    }
    #if ND_TESTING
        // Force missing drawables for a static frame. The next tick may retry
        // the same slot, but a permanently missing drawable must not spin.
        func probeMissingDrawable() {
            live = true
            failDrawable = true
            front = 0
            viewport = Projection(width: 1, height: 1, epoch: 1, seq: 2)
            pool[0] = texture(1, 1, .rgba8Unorm, .shaderRead)
            precondition(pool[0] != nil)
            retryBudget = 1
            retryPresentation(0, 0, 2)
            retryPresentation(0, 1, 1)
            precondition(!pendingVisible && retryBudget == 1)
            for expected in [true, false] {
                precondition(fences[0].wait(timeout: .now()) == .success)
                pendingVisible = false
                draw(0, new: true)
                precondition(pendingVisible == expected && retryBudget == 0)
            }
            precondition(fences[0].wait(timeout: .now()) == .success)
            fences[0].signal()
            live = false
            failDrawable = false
            pool[0] = nil
            front = -1
            viewport = Projection()
        }

        // Force both early returns in the real upload path. No guest is attached.
        func probeRejectedFrames() {
            let previous = standby
            standby = { _ in preconditionFailure("dropped frame changed standby") }
            defer {
                standby = previous
                viewport = Projection()
                live = false
                touchPoint = nil
            }
            var f = NDFrame()
            f.width = 1
            f.height = 1
            f.epoch = 1
            f.geometry = 2
            f.active = 1
            var pixel: UInt32 = 0
            withUnsafeBytes(of: &pixel) { bytes in
                f.bytes = bytes.bindMemory(to: UInt8.self).baseAddress
                for fence in fences { precondition(fence.wait(timeout: .now()) == .success) }
                upload(f)
                for fence in fences { fence.signal() }
                precondition(!live && viewport.epoch == 0 && front == -1)
                live = true
                viewport = Projection(width: 2, height: 2, epoch: 1, geometry: 1)
                touchPoint = (1, 1)
                failAllocation = true
                upload(f)
                failAllocation = false
                precondition(live && viewport.geometry == 1 && touchPoint != nil && front == -1)
                for fence in fences {
                    precondition(fence.wait(timeout: .now()) == .success)
                    fence.signal()
                }
            }
        }

        func drawProbe(_ serial: Int) {
            let w = 320
            let h = 180
            var px = [UInt32](repeating: 0xff2c_2116, count: w * h)
            for y in 0..<h {
                for x in 0..<w {
                    if (x - serial * 6 + 320) % 320 < 30 {
                        px[y * w + x] = 0xffba_d34b
                    } else if (y < 28 || y >= h - 28) && (x < 28 || x >= w - 28) {
                        px[y * w + x] =
                            [0xff00_00ff, 0xff00_ff00, 0xffff_0000, 0xff00_ffff][
                                (y < 28 ? 0 : 2) + (x < 28 ? 0 : 1)]
                    }
                }
            }
            px.withUnsafeBytes { bytes in
                var f = NDFrame()
                f.width = UInt32(w)
                f.height = UInt32(h)
                f.epoch = 1
                f.geometry = 1
                f.active = 1
                f.seq = UInt32(serial)
                f.stamp = Int32(serial)
                f.bytes = bytes.bindMemory(to: UInt8.self).baseAddress
                upload(f)
            }
        }
    #endif
    func restoreVisibility() {
        if live && pendingVisible && visibleForPresentation { redisplay() }
    }
    func redisplay() {
        guard live, front >= 0, visibleForPresentation,
            fences[front].wait(timeout: .now()) == .success
        else { return }
        let held = pendingVisible
        pendingVisible = false
        draw(front, new: held)
    }
    func receive(_ session: UnsafeMutableRawPointer) {
        var f = NDFrame()
        guard nd_take(session, &f) == 1 else { return }
        defer { nd_release(&f) }
        upload(f)
    }
    private func upload(_ f: NDFrame) {
        guard f.active == 1, let data = f.bytes, f.rotation < 4 else {
            reset()
            return
        }
        guard f.epoch >= viewport.epoch else { return }
        let w = Int(f.width)
        let h = Int(f.height)
        var at = -1
        for i in 1...3 {
            let k = (front + i) % 3
            if fences[k].wait(timeout: .now()) == .success {
                at = k
                break
            }
        }
        if at < 0 {
            #if ND_TESTING
                meter.busy()
            #endif
            return
        }
        let reusable = pool[at]?.width == w && pool[at]?.height == h
        guard let tex = reusable ? pool[at] : texture(w, h, .rgba8Unorm, .shaderRead) else {
            fences[at].signal()
            return
        }
        tex.replace(region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: data, bytesPerRow: w * 4)
        pool[at] = tex
        if !live || viewport.epoch != f.epoch || viewport.geometry != f.geometry {
            if live { releaseAll() }
            viewport = Projection(
                width: w, height: h, rot: Int(f.rotation), epoch: f.epoch, geometry: f.geometry, seq: f.seq,
                panelWidth: Int(f.panelWidth), panelHeight: Int(f.panelHeight))
            position()
            live = true
            standby?(false)
        }
        viewport.seq = f.seq
        #if ND_TESTING
            lastStamp = f.stamp
        #endif
        front = at
        retryBudget = 3
        if !visibleForPresentation {
            pendingVisible = true
            #if ND_TESTING
                occluded += 1
            #endif
            fences[at].signal()
            return
        }
        pendingVisible = false
        draw(at, new: true)
    }
    #if ND_TESTING
        func projectedFixture(_ scale: Int) throws -> DataRow {
            guard live, front >= 0, let tex = pool[front], scale == 1 || scale == 2 else {
                throw PreviewError.readback
            }
            let width = viewport.fixtureSize.0 * scale
            let height = viewport.fixtureSize.1 * scale
            let rect = Box.fit(width, height, tex.width, tex.height)
            guard let target = texture(width, height, .bgra8Unorm, .renderTarget),
                let cmd = queue.makeCommandBuffer(), encode(cmd, tex, target, rect)
            else { throw PreviewError.readback }
            cmd.commit()
            cmd.waitUntilCompleted()
            guard cmd.status == .completed else { throw PreviewError.readback }
            func pixel(_ x: Int, _ y: Int) -> UInt32 {
                var result: UInt32 = 0
                target.getBytes(&result, bytesPerRow: 4, from: MTLRegionMake2D(x, y, 1, 1), mipmapLevel: 0)
                return result
            }
            let u = rect.w / 8
            let v = rect.h / 8
            let pts = [
                pixel(rect.x + u, rect.y + v), pixel(rect.x + rect.w - u - 1, rect.y + v),
                pixel(rect.x + u, rect.y + rect.h - v - 1),
                pixel(rect.x + rect.w - u - 1, rect.y + rect.h - v - 1),
            ]
            let a = pixel(0, 0)
            let b = pixel(width - 1, height - 1)
            return [
                "size": [width, height], "scale": scale, "viewport": [rect.x, rect.y, rect.w, rect.h],
                "black": a == 0xff00_0000 && b == a,
                "corners": pts == [0xffff_0000, 0xff00_ff00, 0xff00_00ff, 0xffff_ff00],
            ]
        }
    #endif
    override func mouseDown(with e: NSEvent) {
        endGesture()
        window?.makeFirstResponder(self)
        mouse(e, action: 0)
    }
    override func mouseDragged(with e: NSEvent) { mouse(e, action: 1) }
    override func mouseUp(with e: NSEvent) { mouse(e, action: 2) }
    override func scrollWheel(with e: NSEvent) { handleScroll(e) }
    override func magnify(with e: NSEvent) { handlePinch(e) }
    override func doCommand(by selector: Selector) { selectorCommand(selector) }
    override func flagsChanged(with e: NSEvent) { modifiers(e) }
    override func keyDown(with e: NSEvent) { press(e) }
    override func keyUp(with e: NSEvent) { releaseKey(e) }
    override func resignFirstResponder() -> Bool {
        releaseAll()
        return super.resignFirstResponder()
    }
}
