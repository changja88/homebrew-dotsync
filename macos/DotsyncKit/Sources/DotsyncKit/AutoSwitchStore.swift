import Foundation

/// auto-switch.json and auto-switch-log.json, next to usage.json: the app
/// writes them, the checker and the widget read them. Codex's are
/// codex-auto-switch.json and codex-auto-switch-log.json; the checker notes
/// there when it last asked for Codex's usage.
public struct AutoSwitchStore: Sendable {
    public let settingsURL: URL
    public let logURL: URL

    /// The newest entries the log keeps.
    static let logLimit = 50

    public init(directory: URL, tool: AccountTool = .claude) {
        settingsURL = directory.appendingPathComponent("\(tool.filePrefix)auto-switch.json")
        logURL = directory.appendingPathComponent("\(tool.filePrefix)auto-switch-log.json")
    }

    /// The store in the app group container, beside usage.json.
    public static func shared(_ tool: AccountTool = .claude) -> AutoSwitchStore? {
        FileManager.default
            .containerURL(forSecurityApplicationGroupIdentifier: UsageStore.appGroup)
            .map { AutoSwitchStore(directory: $0, tool: tool) }
    }

    /// Off until it is turned on, and when the file can't be read.
    public func loadSettings() -> AutoSwitchSettings {
        guard let data = try? Data(contentsOf: settingsURL) else { return .off }
        return (try? UsageJSON.decoder().decode(AutoSwitchSettings.self, from: data)) ?? .off
    }

    public func save(_ settings: AutoSwitchSettings) throws {
        try write(settings, to: settingsURL)
    }

    /// Reads the file again and changes it: a run that took seconds keeps
    /// what the person turned on, off or chose meanwhile.
    public func updateSettings(_ change: (inout AutoSwitchSettings) -> Void) throws {
        var settings = loadSettings()
        change(&settings)
        try save(settings)
    }

    /// Why "사용" must not switch now, or nil: while auto switch is on it
    /// alone switches (spec 5.8). The window, its links and the widget's
    /// buttons all ask here.
    public func manualSwitchBlock() -> String? {
        loadSettings().enabled ? AutoSwitchText.manualBlocked : nil
    }

    /// Calls back on `queue` when the settings or the log change on disk,
    /// written by this app, the checker or anyone else; nil when their
    /// folder can't be watched. Keep the watch: it ends when released.
    public func watch(queue: DispatchQueue = .main, _ onChange: @escaping @Sendable () -> Void) -> FolderWatch? {
        FolderWatch(folder: settingsURL.deletingLastPathComponent(), files: [settingsURL, logURL], queue: queue,
                    onChange: onChange)
    }

    /// Newest first.
    public func loadLog() -> [AutoSwitchLogEntry] {
        guard let data = try? Data(contentsOf: logURL) else { return [] }
        return (try? UsageJSON.decoder().decode([AutoSwitchLogEntry].self, from: data)) ?? []
    }

    public func append(_ entry: AutoSwitchLogEntry) throws {
        try write(Array(([entry] + loadLog()).prefix(Self.logLimit)), to: logURL)
    }

    /// Atomic: the widget and the checker never read half a file.
    private func write<Value: Encodable>(_ value: Value, to url: URL) throws {
        try FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try UsageJSON.encoder().encode(value).write(to: url, options: .atomic)
    }
}
