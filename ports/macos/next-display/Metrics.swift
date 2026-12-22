import Darwin
import Foundation
import Metal
import QuartzCore

typealias DataRow = [String: Any]
func clockNow() -> Double { CACurrentMediaTime() }
func round3(_ x: Double) -> Double { (x * 1000).rounded() / 1000 }
#if ND_TESTING
func percentile(_ values: [Double], _ p: Double) -> Double {
    let v = values.sorted()
    if v.isEmpty { return -1 }
    return v[max(0, min(v.count - 1, Int(ceil(Double(v.count) * p)) - 1))]
}
#endif
func writeReport(_ r: DataRow) {
    guard let d = try? JSONSerialization.data(withJSONObject: r, options: [.sortedKeys]) else { return }
    var line = d
    line.append(10)
    line.withUnsafeBytes { b in
        guard let p = b.baseAddress else { return }
        var sent = 0
        while sent < b.count {
            let n = Darwin.write(STDOUT_FILENO, p.advanced(by: sent), b.count - sent)
            if n < 0 && errno == EINTR { continue }
            if n <= 0 { return }
            sent += n
        }
    }
}
#if ND_TESTING
struct Mark {
    var time: Double
    var seq: UInt32
    var stamp: Int32
    var epoch: UInt64
}
final class Meter: @unchecked Sendable {
    let lock = NSLock()
    private var marks: [Mark] = []
    private var samples: [Mark] = []
    private var total = 0, nonpositive = 0, gpuErrors = 0
    private var start = 0.0, stop = 0.0
    private var sampleCPU = 0.0, rss: UInt64 = 0, memory: UInt64 = 0, samplesM = 0
    private var baseline = NDStats()
    private var startSubmitted = 0, startLate = 0, startFailures = 0, startNoTime = 0
    var submitted = 0, late = 0
    private(set) var measuring = false
    func didPresent(_ time: Double, _ seq: UInt32, _ stamp: Int32, _ epoch: UInt64) {
        lock.lock()
        defer { lock.unlock() }
        if time <= 0 || !time.isFinite {
            nonpositive += 1
            return
        }
        let m = Mark(time: time, seq: seq, stamp: stamp, epoch: epoch)
        total += 1
        marks.append(m)
        if marks.count > 180 { marks.removeFirst(60) }
        if measuring && time >= start && (stop <= 0 || time < stop) { samples.append(m) }
    }
    func failure() {
        lock.lock()
        gpuErrors += 1
        lock.unlock()
    }
    func summary() -> DataRow {
        lock.lock()
        defer { lock.unlock() }
        let tick = clockNow()
        return [
            "presented": total, "current_fps": marks.filter { $0.time >= tick - 1 }.count,
            "no_time": nonpositive, "gpu_errors": gpuErrors, "submitted": submitted, "busy": late,
            "last_presented": round3(marks.last?.time ?? 0),
        ]
    }
    func begin(_ stats: NDStats) {
        let r = nd_resources()
        lock.lock()
        defer { lock.unlock() }
        baseline = stats
        startSubmitted = submitted
        startLate = late
        startFailures = gpuErrors
        startNoTime = nonpositive
        rss = r.rss
        memory = r.footprint
        samplesM = 1
        sampleCPU = r.cpu
        samples.removeAll(keepingCapacity: true)
        stop = 0
        start = clockNow()
        measuring = true
    }
    func sample() {
        if !measuring || stop > 0 { return }
        let r = nd_resources()
        memory = max(memory, r.footprint)
        rss = max(rss, r.rss)
        samplesM += 1
    }
    func end(_ stats: NDStats, reply: @escaping (DataRow) -> Void) {
        let r = nd_resources()
        lock.lock()
        stop = clockNow()
        let s = stop - start
        let submittedCount = submitted - startSubmitted
        let busyCount = late - startLate
        let mem = max(r.footprint, memory)
        let peakRSS = max(r.rss, rss)
        let cpu = (r.cpu - sampleCPU) * 100 / max(s, 0.001)
        lock.unlock()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [self] in
            lock.lock()
            measuring = false
            let times = samples.filter { $0.time >= start && $0.time < stop }.sorted { $0.time < $1.time }
            let failed = gpuErrors - startFailures
            let missing = nonpositive - startNoTime
            lock.unlock()
            let valid = times.filter { $0.stamp >= 0 }
            var dt = [Double]()
            var gaps = 0
            var tears = 0
            var repeated = 0
            var unique = [Mark]()
            for x in valid {
                if let last = unique.last {
                    if last.stamp == x.stamp {
                        repeated += 1
                        continue
                    }
                    if last.stamp > x.stamp || last.epoch != x.epoch {
                        tears += 1
                        continue
                    }
                    gaps += max(0, Int(x.stamp - last.stamp) - 1)
                    dt.append((x.time - last.time) * 1000)
                }
                unique.append(x)
            }
            var count = 0
            var rate = 0.0
            if let a = unique.first, let z = unique.last, z.time > a.time {
                count = Int(z.stamp - a.stamp) + 1
                rate = Double(count - 1) / (z.time - a.time)
            }
            var info: DataRow = [
                "seconds": round3(s), "cpu_pct": round3(cpu),
                "peak_rss_mib": round3(Double(peakRSS) / 1_048_576),
                "peak_phys_mib": round3(Double(mem) / 1_048_576), "memory_samples": samplesM + 1,
                "presented": times.count, "unique": unique.count, "fps": s > 0 ? round3(Double(unique.count) / s) : 0,
                "all_presented_fps": s > 0 ? round3(Double(times.count) / s) : 0,
                "first_ms": round3(((unique.first?.time ?? start) - start) * 1000),
                "last_ms": round3(((unique.last?.time ?? start) - start) * 1000),
                "interval_count": dt.count, "over_25ms": dt.filter { $0 > 25.0 }.count,
                "p50_ms": round3(percentile(dt, 0.50)),
                "p95_ms": round3(percentile(dt, 0.95)), "p99_ms": round3(percentile(dt, 0.99)),
                "max_ms": round3(dt.max() ?? 0), "source_in_span": count, "source_fps": round3(rate),
                "present_gaps": gaps, "duplicate": repeated, "unreadable": times.count - valid.count,
                "out_of_order": tears, "submitted": submittedCount, "busy": busyCount, "gpu_errors": failed,
                "no_time": missing,
                "single_epoch": stats.epoch == baseline.epoch, "brew_images": r.brew,
            ]
            if stats.epoch == baseline.epoch {
                info["received"] = stats.received - baseline.received
                info["valid"] = stats.valid - baseline.valid
                info["skipped"] = stats.superseded - baseline.superseded
                info["seq_gaps"] = stats.gaps - baseline.gaps
                info["bad"] = stats.invalid - baseline.invalid
            }
            reply(info)
        }
    }
}
#endif
