// Launch Services can supply one process serial number at the edge of
// argv. Keep the listener grammar exact for every application argument.
func listenerArguments(_ arguments: [String]) -> (key: String, manifest: String)? {
    func isSerial(_ arg: String) -> Bool {
        guard arg.hasPrefix("-psn_") else { return false }
        let parts = arg.dropFirst(5).split(separator: "_", omittingEmptySubsequences: false)
        return parts.count == 2 && parts.allSatisfy { part in
            part.utf8.allSatisfy { (48...57).contains($0) } && UInt32(part) != nil
        }
    }
    var args = arguments[...]
    if let first = args.first, isSerial(first) {
        args = args.dropFirst()
    } else if let last = args.last, isSerial(last) {
        args = args.dropLast()
    }
    guard args.starts(with: ["--listen", "--rendezvous"]) else { return nil }
    let values = Array(args.dropFirst(2))
    guard let key = values.first, !key.isEmpty else { return nil }
    if values.count == 1 { return (key, "") }
    guard values.count == 3, values[1] == "--peer-manifest", !values[2].isEmpty else { return nil }
    return (key, values[2])
}
