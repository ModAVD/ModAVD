// A single deadline per subscription. Never restart it for a static image.
struct FrameWait {
    private var deadline: Double?

    mutating func start(now: Double, milliseconds: Int = 2000) {
        deadline = now + Double(milliseconds) / 1000
    }

    mutating func cancel() { deadline = nil }

    mutating func timedOut(now: Double) -> Bool {
        guard let due = deadline, now >= due else { return false }
        deadline = nil
        return true
    }
}
