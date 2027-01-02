import Darwin
import Foundation

// Use the bridge's real structs with deterministic host counters. No window,
// GPU or controller is needed to exercise the callback grace period.
func nd_resources() -> NDResources { NDResources() }

@main
struct MeterTest {
    static func main() {
        let counter = Presentations()
        counter.record(.nan, epoch: 1)
        counter.record(0, epoch: 1)
        counter.record(100, epoch: 1)
        counter.record(100.5, epoch: 1)
        precondition(counter.fps(at: 100.5, epoch: 1) == 2)
        precondition(counter.fps(at: 101, epoch: 1) == 1)
        precondition(counter.fps(at: 101.5, epoch: 1) == 0)
        counter.record(101.6, epoch: 2)
        counter.record(101.7, epoch: 1)
        precondition(counter.fps(at: 101.9, epoch: 1) == 0)
        precondition(counter.fps(at: 101.9, epoch: 2) == 1)
        let meter = Meter()
        var initial = NDStats()
        initial.epoch = 1
        initial.received = 3
        var final = initial
        final.received = 5
        let unexpected: (DataRow) -> Void = { _ in preconditionFailure("unexpected reply") }
        precondition(!meter.end(initial, reply: unexpected))
        precondition(meter.begin(initial))
        precondition(!meter.begin(final))
        let stamp = clockNow()
        DispatchQueue.concurrentPerform(iterations: 16) { _ in meter.sample() }
        meter.submit()
        meter.busy()
        let accepted = meter.end(final) { row in
            precondition(row["presented"] as? Int == 1)
            precondition(row["unique"] as? Int == 1)
            precondition(row["submitted"] as? Int == 1 && row["busy"] as? Int == 1)
            precondition(row["memory_samples"] as? Int == 18)
            precondition(row["received"] as? UInt64 == 2)
            precondition(meter.begin(final))
            meter.didPresent(stamp, 1, 1, 1)
            let next = meter.end(final) { other in
                precondition(other["presented"] as? Int == 0)
                precondition(other["memory_samples"] as? Int == 2)
                precondition(other["received"] as? UInt64 == 0)
                exit(0)
            }
            precondition(next)
        }
        precondition(accepted && !meter.end(final, reply: unexpected))
        precondition(!meter.begin(final))
        meter.sample()
        meter.didPresent(stamp, 1, 1, 1)
        meter.didPresent(clockNow(), 2, 2, 1)
        dispatchMain()
    }
}
