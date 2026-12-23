import CoreGraphics
import Foundation

struct Box {
    var x: Int = 0, y: Int = 0, w: Int = 0, h: Int = 0
    static func fit(_ W: Int, _ H: Int, _ sw: Int, _ sh: Int) -> Box {
        guard W > 0, H > 0, sw > 0, sh > 0 else { return Box() }
        let f = min(Double(W) / Double(sw), Double(H) / Double(sh))
        let w = max(1, Int((Double(sw) * f).rounded()))
        let h = max(1, Int((Double(sh) * f).rounded()))
        return Box(x: (W - w) / 2, y: (H - h) / 2, w: w, h: h)
    }
    func hit(_ ix: Int, _ iy: Int) -> Bool { ix >= x && iy >= y && ix < x + w && iy < y + h }
}
struct Projection {
    var width = 0, height = 0, rot = 0
    var epoch: UInt64 = 0, geometry: UInt64 = 0, seq: UInt32 = 0
    var box = Box()
    // Oriented panel dimensions can differ from the downloaded raster.
    var panelWidth = 0, panelHeight = 0
    // MetalCanvas is flipped. Its local points already run down from the top.
    // AppKit's backing coordinate system can have a negative Y origin.
    static func backingPixel(_ point: CGPoint, in bounds: CGRect, size: CGSize) -> (Int, Int)? {
        guard bounds.contains(point), size.width > 0, size.height > 0 else { return nil }
        let x = (point.x - bounds.minX) * size.width / bounds.width
        let y = (point.y - bounds.minY) * size.height / bounds.height
        return (Int(floor(x)), Int(floor(y)))
    }
    // N11 rotation enum -> clockwise degrees. The incoming RGBA image is top-first.
    var cw: Int {
        switch rot {
        case 0: return 0
        case 1: return 270
        case 2: return 180
        case 3: return 90
        default: return -1
        }
    }
    func place(_ px: Int, _ py: Int) -> (Int, Int, Int, Int)? {
        guard width > 0, height > 0, box.hit(px, py) else { return nil }
        let width = panelWidth > 0 ? panelWidth : self.width
        let height = panelHeight > 0 ? panelHeight : self.height
        // Sample backing-pixel centers, then invert rotation into the natural panel.
        let x = ((px - box.x) * 2 + 1) * width / (2 * box.w)
        let y = ((py - box.y) * 2 + 1) * height / (2 * box.h)
        switch rot {
        case 0: return (x, y, x, y)
        case 3: return (y, width - 1 - x, x, y)
        case 2: return (width - 1 - x, height - 1 - y, x, y)
        case 1: return (height - 1 - y, x, x, y)
        default: return nil
        }
    }
}
