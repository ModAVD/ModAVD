import AppKit
import Foundation
import Metal
import QuartzCore

enum PreviewError: Error { case unavailable, readback }
final class MetalCanvas: NSView {
    weak var owner: DisplayApp?
    var meter = Meter()
    var viewport = Projection()
    var live = false, isEditing = false
    var marked = NSMutableAttributedString(string: "")
    var selection = NSRange(location: NSNotFound, length: 0)
    var caretPos = NSPoint.zero
    var touchPoint: (Int, Int)?
    var keys = [UInt16: Int]()
    var imeCommits = 0, imeCancel = 0, preedits = 0
    var ignored = 0, pointEvents = 0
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
    var occluded = 0, retries = 0
    private var retryBudget = 0
    var visibleForPresentation: Bool {
        guard let host = window else { return false }
        return host.isVisible && !host.isMiniaturized && host.occlusionState.contains(.visible)
    }
    var lastStamp: Int32 = -1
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
        if touchPoint != nil { releaseTouch() }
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
    }
    func reset() {
        releaseAll()
        let old = live
        pendingVisible = false
        live = false
        front = -1
        pool = [nil, nil, nil]
        viewport = Projection()
        standby?(true)
        if old && window?.isVisible == true, let cmd = queue.makeCommandBuffer(),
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
    private func draw(_ slot: Int, new: Bool) {
        let fence = fences[slot]
        guard let tex = pool[slot], let cmd = queue.makeCommandBuffer(), let out = surface.nextDrawable()
        else {
            fence.signal()
            meter.late += 1
            return
        }
        let b = Box.fit(out.texture.width, out.texture.height, tex.width, tex.height)
        guard encode(cmd, tex, out.texture, b) else {
            fence.signal()
            return
        }
        let seq = viewport.seq
        let stamp = lastStamp
        let epoch = viewport.epoch
        let record = meter
        if new {
            out.addPresentedHandler { [weak self] drawable in
                let t = drawable.presentedTime
                record.didPresent(t, seq, stamp, epoch)
                // A transition out of occlusion can retire the first drawable
                // without a presentation. Keep only the newest static frame.
                if t <= 0 {
                    DispatchQueue.main.async { [weak self] in
                        guard let s = self, s.live, s.front == slot, s.viewport.epoch == epoch,
                            s.viewport.seq == seq, s.retryBudget > 0
                        else { return }
                        s.retryBudget -= 1
                        s.retries += 1
                        s.pendingVisible = true
                    }
                }
            }
            record.submitted += 1
        }
        cmd.addCompletedHandler { done in
            if done.status == .error { record.failure() }
            fence.signal()
        }
        cmd.present(out)
        cmd.commit()
    }
    #if ND_TESTING
        func drawProbe(_ serial: Int) {
            let w = 320
            let h = 180
            viewport = Projection(width: w, height: h, rot: 0, epoch: 1, geometry: 1, seq: UInt32(serial))
            position()
            live = true
            lastStamp = Int32(serial)
            standby?(false)
            let slot = serial % 3
            guard fences[slot].wait(timeout: .now()) == .success else {
                meter.late += 1
                return
            }
            if pool[slot] == nil { pool[slot] = texture(w, h, .rgba8Unorm, .shaderRead) }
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
            px.withUnsafeBytes {
                pool[slot]?.replace(
                    region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: $0.baseAddress!,
                    bytesPerRow: w * 4)
            }
            front = slot
            draw(slot, new: true)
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
        guard f.active == 1, let data = f.bytes, f.rotation < 4 else {
            reset()
            return
        }
        guard f.epoch >= viewport.epoch else { return }
        let w = Int(f.width)
        let h = Int(f.height)
        if !live || viewport.epoch != f.epoch || viewport.geometry != f.geometry {
            if live { releaseAll() }
            viewport = Projection(
                width: w, height: h, rot: Int(f.rotation), epoch: f.epoch, geometry: f.geometry, seq: f.seq)
            position()
            live = true
            standby?(false)
        }
        var at = -1
        for i in 1...3 {
            let k = (front + i) % 3
            if fences[k].wait(timeout: .now()) == .success {
                at = k
                break
            }
        }
        if at < 0 {
            meter.late += 1
            return
        }
        if pool[at]?.width != w || pool[at]?.height != h {
            pool[at] = texture(w, h, .rgba8Unorm, .shaderRead)
        }
        guard let tex = pool[at] else {
            fences[at].signal()
            return
        }
        tex.replace(region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: data, bytesPerRow: w * 4)
        viewport.seq = f.seq
        lastStamp = f.stamp
        front = at
        retryBudget = 3
        if !visibleForPresentation {
            pendingVisible = true
            occluded += 1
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
            let portrait = viewport.width < viewport.height
            let width = (portrait ? 489 : 871) * scale
            let height = (portrait ? 817 : 507) * scale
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
        window?.makeFirstResponder(self)
        mouse(e, action: 0)
    }
    override func mouseDragged(with e: NSEvent) { mouse(e, action: 1) }
    override func mouseUp(with e: NSEvent) { mouse(e, action: 2) }
    override func doCommand(by selector: Selector) { selectorCommand(selector) }
    override func flagsChanged(with e: NSEvent) { modifiers(e) }
    override func keyDown(with e: NSEvent) { press(e) }
    override func keyUp(with e: NSEvent) { releaseKey(e) }
    override func resignFirstResponder() -> Bool {
        releaseAll()
        return super.resignFirstResponder()
    }
}
