import CoreGraphics
import Foundation

@main
struct ProjectionTests {
    static func main() {
        let bounds = CGRect(x: 9, y: 17, width: 1280, height: 720)
        for scale in [1, 2] {
            let size = CGSize(width: 1280 * scale, height: 720 * scale)
            func pixel(_ x: CGFloat, _ y: CGFloat) -> (Int, Int)? {
                Projection.backingPixel(
                    CGPoint(x: bounds.minX + x, y: bounds.minY + y), in: bounds, size: size)
            }
            precondition(pixel(0, 0)! == (0, 0))
            precondition(pixel(339, 481)! == (339 * scale, 481 * scale))
            precondition(pixel(1279.75, 719.75)! == (1280 * scale - 1, 720 * scale - 1))
            precondition(pixel(-0.25, 0) == nil && pixel(0, -0.25) == nil)
            precondition(pixel(1280, 0) == nil && pixel(0, 720) == nil)
        }
        for rotation in [Int.min, -1, 4, Int.max] {
            let g = Projection(width: 1, height: 1, rot: rotation, box: Box(w: 1, h: 1))
            precondition(g.cw == -1 && g.place(0, 0) == nil)
        }
        var count = 0
        var rejected = 0
        var scenarios = 0
        for (W, H) in [(720, 1280), (1080, 1920), (1280, 720)] {
            for (rotation, degrees) in [(0, 0), (3, 90), (2, 180), (1, 270)] {
                let w = degrees % 180 == 0 ? W : H
                let h = degrees % 180 == 0 ? H : W
                for (sx, sy) in [
                    (w, h), (w / 2, h / 2), (383, 767), (787, 669), (871, 507), (489, 817), (1279, 719),
                ] {
                    for scale in [1, 2] {
                        let rect = Box.fit(sx * scale, sy * scale, w, h)
                        let g = Projection(
                            width: w, height: h, rot: rotation, epoch: 1, geometry: 1, seq: 37, box: rect)
                        precondition(g.cw == degrees)
                        precondition(
                            rect.x >= 0 && rect.y >= 0 && rect.x + rect.w <= sx * scale
                                && rect.y + rect.h <= sy * scale)
                        for offset in [
                            (-1, 0), (rect.w, 0), (0, -1), (0, rect.h), (-1, rect.h), (rect.w, -1),
                        ] {
                            precondition(g.place(offset.0 + rect.x, offset.1 + rect.y) == nil)
                            rejected += 1
                        }
                        for x in [
                            0, 1, rect.w / 8, rect.w / 3, rect.w / 2, rect.w / 2 + 1, rect.w * 7 / 8,
                            rect.w - 2, rect.w - 1,
                        ] {
                            for y in [
                                0, 1, rect.h / 8, rect.h / 3, rect.h / 2, rect.h / 2 + 1, rect.h * 7 / 8,
                                rect.h - 2, rect.h - 1,
                            ] {
                                let p = g.place(rect.x + x, rect.y + y)!
                                precondition(p.0 >= 0 && p.0 < W && p.1 >= 0 && p.1 < H)
                                var px = p.0
                                var py = p.1
                                var a = W
                                var b = H
                                for _ in 0..<(degrees / 90) {
                                    (px, py) = (b - 1 - py, px)
                                    swap(&a, &b)
                                }
                                let u = Int(floor((Double(x) + 0.5) * Double(w) / Double(rect.w)))
                                let v = Int(floor((Double(y) + 0.5) * Double(h) / Double(rect.h)))
                                precondition(px == u && py == v && p.2 == px && p.3 == py)
                                count += 1
                            }
                        }
                        scenarios += 1
                    }
                }
            }
        }
        let p = Projection(
            width: 720, height: 1280, rot: 3, epoch: 1, geometry: 1, seq: 0,
            box: Box(x: 0, y: 0, w: 360, h: 640))
        let sample = p.place(50, 150)!
        precondition(sample.0 == 301 && sample.1 == 618)
        print(count, rejected, scenarios)
    }
}
