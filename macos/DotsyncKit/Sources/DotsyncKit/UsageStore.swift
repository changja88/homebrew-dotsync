import Foundation

/// usage.json: written by the app, read by the widget. Beside it,
/// live-usage.json: written by claude-hud, read by both; and
/// account-sort.json: the accounts' order, chosen in the app, read by both.
/// Codex's accounts have codex-usage.json and codex-account-sort.json, which
/// only the app reads, and no live numbers.
public struct UsageStore: Sendable {
    public static let appGroup = "GR53VV7ZD2.dotsync"

    public let fileURL: URL
    public let liveURL: URL
    public let sortURL: URL

    public init(directory: URL, tool: AccountTool = .claude) {
        fileURL = directory.appendingPathComponent("\(tool.filePrefix)usage.json")
        liveURL = directory.appendingPathComponent("\(tool.filePrefix)live-usage.json")
        sortURL = directory.appendingPathComponent("\(tool.filePrefix)account-sort.json")
    }

    /// The store in the app group container the widget can read.
    public static func shared(_ tool: AccountTool = .claude) -> UsageStore? {
        FileManager.default
            .containerURL(forSecurityApplicationGroupIdentifier: appGroup)
            .map { UsageStore(directory: $0, tool: tool) }
    }

    /// nil before the first save, or when the file can't be read.
    public func load() -> UsageFile? {
        guard let data = try? Data(contentsOf: fileURL) else { return nil }
        return try? UsageJSON.decoder().decode(UsageFile.self, from: data)
    }

    /// nil without claude-hud's snapshot, or when it can't be read.
    public func loadLive() -> LiveUsage? {
        (try? Data(contentsOf: liveURL)).flatMap(LiveUsage.init(json:))
    }

    /// `mostLeft` until one is chosen, and when the file can't be read.
    public func loadSort() -> UsageSort {
        guard let data = try? Data(contentsOf: sortURL) else { return .mostLeft }
        return (try? UsageJSON.decoder().decode(UsageSort.self, from: data)) ?? .mostLeft
    }

    public func save(_ file: UsageFile) throws {
        try write(file, to: fileURL)
    }

    public func save(_ sort: UsageSort) throws {
        try write(sort, to: sortURL)
    }

    /// Atomic: the widget never reads half a file.
    private func write<Value: Encodable>(_ value: Value, to url: URL) throws {
        try FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try UsageJSON.encoder().encode(value).write(to: url, options: .atomic)
    }
}
